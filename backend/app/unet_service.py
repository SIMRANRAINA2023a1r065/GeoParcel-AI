"""Live U-Net inference service matching backend/model/U-Net_Training.ipynb exactly.

Verified architecture & preprocessing (from U-Net_Training.ipynb Cells 7, 9, 13, 17, 19, 21, 23, 25, 27, 31, 33, 37, 39):
  - Library: segmentation_models_pytorch
  - Model: smp.Unet(
        encoder_name="resnet34", encoder_weights=None,
        in_channels=4, classes=9, activation=None
    )
  - Checkpoint: backend/model/Jammu_U-Net_Best_Model.pth (epoch 37, val_loss 0.3738)
  - Task: 9-class Dynamic World multiclass land-cover segmentation (NOT binary building instance detection;
    class 6 is pixel-level "Built-up Area / Settlements").
  - Input bands (4): ('B2', 'B3', 'B4', 'B8') = Blue, Green, Red, NIR
  - Normalization: per-band 2nd-98th percentile min-max stretch over valid finite pixels,
    clipped to [0, 1]; invalid/nodata pixels set to 0.0
  - Tiling: 256x256 non-overlapping tiles, edge zero-padded, cropped back
  - Output: uint8 single-band class IDs 0..8, nodata=255, LZW GeoTIFF + EPSG:3857 RGBA PNG

All uploads and live predictions are saved separately under backend/data/uploads/ and
backend/data/predictions/<id>/ so original checkpoints, rasters, and verified vector
layers are never modified or overwritten.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import rasterio
from PIL import Image
from pyproj import CRS, Transformer
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds

from . import gis_data, settings
from .raster_service import LAND_COVER_LEGEND, _build_lut

TILE_SIZE = 256
INFER_BATCH_SIZE = max(1, int(os.getenv("UNET_BATCH_SIZE", "8")))
NUM_CLASSES = 9
IN_CHANNELS = 4
NODATA_VALUE = 255
DEFAULT_BANDS = (1, 2, 3, 4)
EXPECTED_BAND_NAMES = ("B2 (Blue)", "B3 (Green)", "B4 (Red)", "B8 (NIR)")
ALLOWED_RASTER_EXTS = {".tif", ".tiff", ".geotiff"}
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "1024"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

PREDICTIONS_DIR = settings.DATA_DIR / "predictions"
UPLOADS_DIR = settings.DATA_DIR / "uploads"
_ID_RE = re.compile(r"^[a-f0-9]{12}$")
_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

# Verified training configuration recorded directly in U-Net_Training.ipynb
NOTEBOOK_TRAINING_CONFIG = {
    "source_notebook": "U-Net_Training.ipynb",
    "dataset_image": "Jammu_Sentinel2_RGB_2025.tif (7992x6508, EPSG:32643, 10 m, B2/B3/B4/B8)",
    "dataset_labels": "Jammu_LandCover_2025.tif (Dynamic World 9 classes, 0..8)",
    "valid_tiles_total": 354,
    "train_tiles": 247,
    "val_tiles": 53,
    "test_tiles": 54,
    "tile_size": TILE_SIZE,
    "stride": TILE_SIZE,
    "min_valid_ratio": 0.70,
    "augmentation": "Random horizontal flip, vertical flip, 90° rotations",
    "batch_size": 8,
    "epochs": 40,
    "best_epoch": 37,
    "best_val_loss": 0.3738,
    "best_val_iou": 0.5852,
    "loss_function": "CrossEntropyLoss(weight=class_weights, ignore_index=255)",
    "class_weights": [0.1352, 0.0288, 0.2941, 2.2904, 0.0317, 0.0886, 0.0367, 0.1226, 5.0],
    "optimizer": "AdamW(lr=0.0003, weight_decay=0.0001)",
    "scheduler": "CosineAnnealingLR(T_max=40)",
    "encoder_init_weights_during_training": "imagenet",
    "checkpoint_format": "PyTorch dict with keys: epoch, model_state_dict, optimizer_state_dict, val_loss, val_iou, class_weights",
}

# Verified test metrics recorded directly in U-Net_Training.ipynb (Cells 25 & 27)
NOTEBOOK_TEST_METRICS = {
    "source_notebook": "U-Net_Training.ipynb",
    "note": "Offline test-set evaluation recorded in U-Net_Training.ipynb (not accuracy of new live uploads).",
    "test_loss": 0.3659,
    "test_miou": 0.5603,
    "test_miou_pct": 56.03,
    "class_iou_pct": {
        0: 75.80,
        1: 86.84,
        2: 21.94,
        3: 0.00,
        4: 85.48,
        5: 47.65,
        6: 79.61,
        7: 63.65,
        8: 0.00,
    },
}

_MODEL_LOCK = threading.Lock()
_MODEL: Any = None
_DEVICE: str = "cpu"
_CKPT_META: dict[str, Any] = {}
_LOAD_ERROR: Optional[str] = None

_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_MAX_JOBS = 100


def _checkpoint_path() -> Path:
    return settings.MODEL_DIR / gis_data.MODEL_CHECKPOINT


def _discover_checkpoints() -> dict[str, Any]:
    path = _checkpoint_path()
    other_pth = []
    if settings.MODEL_DIR.is_dir():
        for p in sorted(settings.MODEL_DIR.glob("*.pth")):
            if p.name != gis_data.MODEL_CHECKPOINT:
                other_pth.append({"filename": p.name, "size_bytes": p.stat().st_size})
    return {
        "filename": gis_data.MODEL_CHECKPOINT,
        "path": str(path),
        "exists": path.is_file(),
        "size_bytes": path.stat().st_size if path.is_file() else 0,
        "other_checkpoints_in_model_dir": other_pth,
    }


def _dependency_status() -> dict[str, Any]:
    torch_ok = importlib.util.find_spec("torch") is not None
    smp_ok = importlib.util.find_spec("segmentation_models_pytorch") is not None
    cuda_available = False
    torch_version = None
    smp_version = None
    if torch_ok and _MODEL is not None:
        torch_version = _CKPT_META.get("torch_version")
        smp_version = _CKPT_META.get("smp_version")
        cuda_available = _DEVICE == "cuda"
    elif torch_ok:
        try:
            import torch

            torch_version = torch.__version__
            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            pass
    return {
        "torch_installed": torch_ok,
        "segmentation_models_pytorch_installed": smp_ok,
        "cuda_available": cuda_available,
        "torch_version": torch_version,
        "smp_version": smp_version,
        "ml_ready": torch_ok and smp_ok,
    }


def load_model(force: bool = False) -> tuple[Any, str, dict[str, Any]]:
    """Lazily load and cache the trained SMP U-Net checkpoint on CPU (or CUDA if available).

    Strictly refuses to instantiate or run with random weights when the checkpoint is missing
    or incompatible.
    """
    global _MODEL, _DEVICE, _CKPT_META, _LOAD_ERROR

    with _MODEL_LOCK:
        if _MODEL is not None and not force:
            return _MODEL, _DEVICE, _CKPT_META

        ckpt_path = _checkpoint_path()
        if not ckpt_path.is_file():
            _LOAD_ERROR = (
                f"Trained checkpoint not found at {ckpt_path}. "
                f"Place '{gis_data.MODEL_CHECKPOINT}' in backend/model/ before running inference."
            )
            raise FileNotFoundError(_LOAD_ERROR)

        try:
            import torch
            import segmentation_models_pytorch as smp
        except ImportError as e:
            _LOAD_ERROR = (
                f"Missing ML dependency: {e}. Install PyTorch and segmentation-models-pytorch "
                f"(see backend/requirements.txt)."
            )
            raise RuntimeError(_LOAD_ERROR)

        try:
            device = "cuda" if torch.cuda.is_available() else "cpu"
            model = smp.Unet(
                encoder_name="resnet34",
                encoder_weights=None,  # Weights loaded strictly from trained checkpoint
                in_channels=IN_CHANNELS,
                classes=NUM_CLASSES,
                activation=None,
            )
            ckpt = torch.load(ckpt_path, map_location=device, weights_only=False)
            if isinstance(ckpt, dict) and "model_state_dict" in ckpt:
                state_dict = ckpt["model_state_dict"]
                ckpt_format = "dict(model_state_dict)"
            elif isinstance(ckpt, dict) and any(k.startswith(("encoder.", "decoder.", "segmentation_head.")) for k in ckpt):
                state_dict = ckpt
                ckpt_format = "raw_state_dict"
            else:
                raise ValueError(
                    "Checkpoint format is incompatible: expected a dict containing 'model_state_dict' "
                    "or a matching SMP U-Net state_dict."
                )

            model.load_state_dict(state_dict, strict=True)
            model.to(device)
            model.eval()

            meta: dict[str, Any] = {
                "filename": ckpt_path.name,
                "size_bytes": ckpt_path.stat().st_size,
                "checkpoint_format": ckpt_format,
                "torch_version": torch.__version__,
                "smp_version": smp.__version__,
                "device": device,
                "cuda_available": bool(torch.cuda.is_available()),
                "parameters": int(sum(p.numel() for p in model.parameters())),
            }
            if isinstance(ckpt, dict) and "model_state_dict" in ckpt:
                meta["keys"] = sorted(list(ckpt.keys()))
                meta["epoch"] = ckpt.get("epoch")
                meta["val_loss"] = round(float(ckpt["val_loss"]), 4) if ckpt.get("val_loss") is not None else None
                meta["val_iou"] = round(float(ckpt["val_iou"]), 4) if ckpt.get("val_iou") is not None else None
                meta["val_iou_pct"] = round(float(ckpt["val_iou"]) * 100.0, 2) if ckpt.get("val_iou") is not None else None
                cw = ckpt.get("class_weights")
                if cw is not None:
                    meta["class_weights"] = [round(float(v), 4) for v in cw.tolist()]

            _MODEL = model
            _DEVICE = device
            _CKPT_META = meta
            _LOAD_ERROR = None
            return _MODEL, _DEVICE, _CKPT_META
        except Exception as e:
            _LOAD_ERROR = str(e)
            raise


def _class_list_with_metrics() -> list[dict[str, Any]]:
    return [
        {
            **c,
            "test_iou_pct": NOTEBOOK_TEST_METRICS["class_iou_pct"].get(c["id"]),
        }
        for c in gis_data.LAND_COVER_CLASSES
    ]


def get_model_status() -> dict[str, Any]:
    """Return model availability, dependency status, architecture specs, and metrics."""
    ckpt_info = _discover_checkpoints()
    deps = _dependency_status()
    ready = bool(ckpt_info["exists"] and deps["ml_ready"] and _LOAD_ERROR is None)
    if _MODEL is not None:
        ready = True
    return {
        "checkpoint": ckpt_info,
        "dependencies": deps,
        "loaded": _MODEL is not None,
        "ready": ready,
        "device": _DEVICE if _MODEL is not None else ("cuda" if deps["cuda_available"] else "cpu"),
        "load_error": _LOAD_ERROR,
        "task_type": "multiclass_land_cover_segmentation",
        "supports_building_count": False,
        "supports_built_up_area": True,
        "task_note": (
            "9-class Dynamic World multiclass land-cover model. Class 6 reports pixel-level "
            "'Built-up Area / Settlements' area (m², ha, km²), not discrete building polygon counts."
        ),
        "architecture": {
            "library": "segmentation_models_pytorch",
            "model": "Unet",
            "encoder_name": "resnet34",
            "in_channels": IN_CHANNELS,
            "classes": NUM_CLASSES,
            "activation": None,
            "tile_size": TILE_SIZE,
            "stride": TILE_SIZE,
            "nodata_value": NODATA_VALUE,
        },
        "preprocessing": {
            "expected_bands": list(EXPECTED_BAND_NAMES),
            "default_band_order": list(DEFAULT_BANDS),
            "normalization": "Per-band 2nd-98th percentile min-max stretch over valid finite pixels, clipped to [0, 1]",
            "crs_training": "EPSG:32643",
            "resolution_m": 10,
            "supported_formats": sorted(ALLOWED_RASTER_EXTS),
            "max_upload_mb": MAX_UPLOAD_MB,
        },
        "checkpoint_metadata": _CKPT_META if _CKPT_META else None,
        "evaluation": NOTEBOOK_TEST_METRICS,
        "classes": _class_list_with_metrics(),
    }


def get_model_info() -> dict[str, Any]:
    """Return full model architecture, training configuration, checkpoint schema, and class labels."""
    status = get_model_status()
    return {
        **status,
        "training_config": NOTEBOOK_TRAINING_CONFIG,
        "input_specification": {
            "channels": IN_CHANNELS,
            "bands": list(EXPECTED_BAND_NAMES),
            "default_band_order": list(DEFAULT_BANDS),
            "tile_dimensions": [TILE_SIZE, TILE_SIZE],
            "arbitrary_scene_dimensions": True,
            "tiling_strategy": "Non-overlapping 256x256 tiles; edge tiles zero-padded and cropped back to original dimensions",
            "nodata_handling": "Pixels with non-finite values or matching source nodata are masked out and written as 255",
            "requires_crs": True,
            "supported_formats": sorted(ALLOWED_RASTER_EXTS),
        },
        "output_specification": {
            "dtype": "uint8",
            "bands": 1,
            "nodata": NODATA_VALUE,
            "compression": "lzw",
            "format": "GeoTIFF (original CRS, transform, dimensions preserved) + EPSG:3857 RGBA PNG overlay",
            "area_units": ["m2", "hectares", "km2", "percentage"],
        },
    }


# ---------------------------------------------------------------- job progress tracking
def _sanitize_job_id(job_id: Optional[str]) -> str:
    if job_id and _JOB_ID_RE.match(job_id):
        return job_id
    return uuid.uuid4().hex[:12]


def init_job(job_id: Optional[str] = None, filename: str = "") -> str:
    jid = _sanitize_job_id(job_id)
    now = datetime.now(timezone.utc).isoformat()
    with _JOBS_LOCK:
        if len(_JOBS) >= _MAX_JOBS:
            oldest = sorted(_JOBS.items(), key=lambda kv: kv[1].get("created_at", ""))[:20]
            for k, _ in oldest:
                _JOBS.pop(k, None)
        _JOBS[jid] = {
            "job_id": jid,
            "status": "queued",
            "stage": "queued",
            "message": "Waiting to start inference…",
            "progress_pct": 0.0,
            "tiles_done": 0,
            "tiles_total": 0,
            "input_filename": filename,
            "prediction_id": None,
            "error": None,
            "created_at": now,
            "updated_at": now,
        }
    return jid


def update_job(job_id: str, **updates: Any) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return
        job.update(updates)
        job["updated_at"] = datetime.now(timezone.utc).isoformat()


def get_job(job_id: str) -> Optional[dict[str, Any]]:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return dict(job) if job else None


# ---------------------------------------------------------------- upload validation
def parse_band_order(bands_str: str) -> tuple[int, int, int, int]:
    parts = [p.strip() for p in (bands_str or "1,2,3,4").split(",") if p.strip()]
    if len(parts) != IN_CHANNELS:
        raise ValueError(f"Expected exactly {IN_CHANNELS} comma-separated 1-based band indices (for B2, B3, B4, B8).")
    try:
        idxs = tuple(int(p) for p in parts)
    except ValueError:
        raise ValueError("Band indices must be integers (e.g. '1,2,3,4').")
    if any(b < 1 for b in idxs):
        raise ValueError("Band indices are 1-based and must be >= 1.")
    return idxs  # type: ignore[return-value]


def sanitize_filename(filename: Optional[str], default: str = "upload.tif") -> str:
    raw = (filename or default).strip()
    name = Path(raw).name
    return name if name else default


def inspect_geotiff(path: Path, bands: tuple[int, int, int, int] = DEFAULT_BANDS) -> dict[str, Any]:
    """Validate that `path` is a readable, georeferenced raster compatible with the 4-band U-Net."""
    try:
        ds = rasterio.open(path)
    except Exception:
        raise ValueError("Uploaded file could not be opened as a GeoTIFF satellite image.")

    with ds:
        if ds.crs is None:
            raise ValueError("Uploaded GeoTIFF has no CRS / georeferencing metadata.")
        if ds.width <= 0 or ds.height <= 0:
            raise ValueError("Uploaded GeoTIFF has invalid dimensions.")
        if ds.count < max(bands):
            raise ValueError(
                f"Raster has {ds.count} band(s); U-Net requires 4 Sentinel-2 bands (B2, B3, B4, B8) "
                f"and band index {max(bands)} was requested."
            )

        bounds_native = [round(float(x), 3) for x in ds.bounds]
        try:
            west, south, east, north = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
            bounds_wgs84 = {
                "west": round(float(west), 6),
                "south": round(float(south), 6),
                "east": round(float(east), 6),
                "north": round(float(north), 6),
            }
        except Exception:
            bounds_wgs84 = None

        tiles_y = math.ceil(ds.height / TILE_SIZE)
        tiles_x = math.ceil(ds.width / TILE_SIZE)

        return {
            "crs": str(ds.crs),
            "driver": ds.driver,
            "band_count": ds.count,
            "band_descriptions": [d or f"Band {i + 1}" for i, d in enumerate(ds.descriptions)],
            "dtype": str(ds.dtypes[0]),
            "width": ds.width,
            "height": ds.height,
            "resolution": [round(float(ds.res[0]), 3), round(float(ds.res[1]), 3)],
            "nodata": None if ds.nodata is None else (float(ds.nodata) if math.isfinite(float(ds.nodata)) else str(ds.nodata)),
            "bounds_native": {
                "left": bounds_native[0],
                "bottom": bounds_native[1],
                "right": bounds_native[2],
                "top": bounds_native[3],
            },
            "bounds_wgs84": bounds_wgs84,
            "tile_grid": {"rows": tiles_y, "cols": tiles_x, "total_tiles": tiles_y * tiles_x, "tile_size": TILE_SIZE},
            "file_size_bytes": path.stat().st_size,
        }


def save_and_validate_upload(
    src_path: Path,
    original_filename: str,
    bands: tuple[int, int, int, int] = DEFAULT_BANDS,
) -> dict[str, Any]:
    """Validate an uploaded GeoTIFF and persist it safely under backend/data/uploads/<upload_id>/."""
    safe_name = sanitize_filename(original_filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_RASTER_EXTS:
        raise ValueError(f"Unsupported file format '{ext or 'none'}'. Upload a GeoTIFF ({', '.join(sorted(ALLOWED_RASTER_EXTS))}).")
    size = src_path.stat().st_size
    if size <= 0:
        raise ValueError("Uploaded file is empty.")
    if size > MAX_UPLOAD_BYTES:
        raise ValueError(f"Uploaded file exceeds the {MAX_UPLOAD_MB} MB limit.")

    info = inspect_geotiff(src_path, bands=bands)
    upload_id = uuid.uuid4().hex[:12]
    upload_dir = UPLOADS_DIR / upload_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"input{ext}"
    shutil.move(str(src_path), str(dest))

    meta = {
        "upload_id": upload_id,
        "original_filename": safe_name,
        "stored_extension": ext,
        "bands_validated": list(bands),
        "created_at": datetime.now(timezone.utc).isoformat(),
        **info,
    }
    (upload_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def resolve_upload(upload_id: str) -> tuple[Path, dict[str, Any]]:
    if not _ID_RE.match(upload_id or ""):
        raise ValueError("Invalid upload_id format.")
    upload_dir = (UPLOADS_DIR / upload_id).resolve()
    try:
        upload_dir.relative_to(UPLOADS_DIR.resolve())
    except ValueError:
        raise ValueError("Invalid upload_id path.")
    meta_file = upload_dir / "meta.json"
    if not meta_file.is_file():
        raise FileNotFoundError(f"Uploaded image '{upload_id}' not found.")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    ext = meta.get("stored_extension", ".tif")
    img_path = upload_dir / f"input{ext}"
    if not img_path.is_file():
        raise FileNotFoundError(f"Uploaded raster file for '{upload_id}' is missing.")
    return img_path, meta


# ---------------------------------------------------------------- preprocessing & geometry
def _preprocess_image(arr: np.ndarray, src_nodata: Optional[float]) -> tuple[np.ndarray, np.ndarray]:
    """Exact Cell 9 preprocessing from U-Net_Training.ipynb."""
    image = arr.astype(np.float32, copy=True)
    valid_mask = np.all(np.isfinite(image), axis=0)
    if src_nodata is not None:
        try:
            nd = float(src_nodata)
            if np.isfinite(nd):
                valid_mask &= np.all(image != nd, axis=0)
        except (TypeError, ValueError):
            pass
    if not valid_mask.any():
        raise ValueError("Uploaded GeoTIFF contains no valid (finite, non-nodata) pixels.")

    for i in range(image.shape[0]):
        band = image[i]
        valid = band[valid_mask]
        low, high = np.percentile(valid, [2, 98])
        image[i] = np.where(
            valid_mask,
            np.clip((band - low) / (high - low + 1e-8), 0.0, 1.0),
            0.0,
        )
    return image, valid_mask


def _pixel_area_m2(transform, crs, height: int = 0) -> float:
    """Compute ground pixel area in m² (matches Cell 39 determinant formula for projected CRS)."""
    c = CRS.from_user_input(crs)
    det = abs(float(transform.a * transform.e - transform.b * transform.d))
    if c.is_geographic:
        center_lat = transform.f + transform.e * (height / 2.0 if height else 0.0)
        lat = Transformer.from_crs(c, 4326, always_xy=True).transform(transform.c, center_lat)[1]
        m_per_deg_lon = 111320.0 * math.cos(math.radians(lat))
        m_per_deg_lat = 110540.0
        return float(det * m_per_deg_lon * m_per_deg_lat)
    return float(det)


def _render_prediction_overlay(pred_tif: Path, out_png: Path, max_size: int = 1200) -> tuple[list[list[float]], dict[str, float], int, int]:
    """Warp uint8 prediction GeoTIFF to EPSG:3857 RGBA PNG for exact Leaflet ImageOverlay alignment."""
    max_size = max(256, min(2048, int(max_size)))
    lut = _build_lut(LAND_COVER_LEGEND)

    with rasterio.open(pred_tif) as ds:
        tr_full, w_full, h_full = calculate_default_transform(
            ds.crs, "EPSG:3857", ds.width, ds.height, *ds.bounds
        )
        scale = max(w_full, h_full) / float(max_size)
        if scale > 1.0:
            out_w = max(1, int(round(w_full / scale)))
            out_h = max(1, int(round(h_full / scale)))
        else:
            out_w, out_h = w_full, h_full
        out_tr = tr_full * tr_full.scale(w_full / out_w, h_full / out_h)
        dst = np.full((out_h, out_w), NODATA_VALUE, dtype=np.uint8)
        reproject(
            source=rasterio.band(ds, 1),
            destination=dst,
            src_transform=ds.transform,
            src_crs=ds.crs,
            src_nodata=NODATA_VALUE,
            dst_transform=out_tr,
            dst_crs="EPSG:3857",
            dst_nodata=NODATA_VALUE,
            resampling=Resampling.nearest,
        )
        b_3857 = array_bounds(out_h, out_w, out_tr)
        west, south, east, north = transform_bounds("EPSG:3857", "EPSG:4326", *b_3857)
        leaflet_bounds = [[round(south, 6), round(west, 6)], [round(north, 6), round(east, 6)]]
        bounds_wgs84 = {
            "west": round(west, 6),
            "south": round(south, 6),
            "east": round(east, 6),
            "north": round(north, 6),
        }

    rgba = lut[dst]
    rgba[dst == NODATA_VALUE, 3] = 0
    Image.fromarray(rgba, mode="RGBA").save(out_png, format="PNG", optimize=True, compress_level=6)
    return leaflet_bounds, bounds_wgs84, out_w, out_h


# ---------------------------------------------------------------- inference
def predict_geotiff(
    input_path: Path,
    original_filename: str = "upload.tif",
    bands: tuple[int, int, int, int] = DEFAULT_BANDS,
    max_overlay_size: int = 1200,
    job_id: Optional[str] = None,
) -> dict[str, Any]:
    """Run exact tiled 256x256 U-Net inference on a 4-band Sentinel-2 GeoTIFF."""
    safe_name = sanitize_filename(original_filename)
    jid = job_id if (job_id and get_job(job_id) is not None) else init_job(job_id, filename=safe_name)
    t0 = time.perf_counter()

    try:
        update_job(jid, status="running", stage="validating", message="Validating GeoTIFF metadata…", progress_pct=5.0)
        try:
            ds = rasterio.open(input_path)
        except Exception:
            raise ValueError("Uploaded file could not be opened as a GeoTIFF.")

        with ds:
            if ds.crs is None:
                raise ValueError("Uploaded GeoTIFF has no CRS / georeferencing.")
            if ds.width <= 0 or ds.height <= 0:
                raise ValueError("Uploaded GeoTIFF has invalid dimensions.")
            if ds.count < max(bands):
                raise ValueError(
                    f"Raster has {ds.count} band(s); U-Net requires 4 Sentinel-2 bands (B2, B3, B4, B8) "
                    f"and band index {max(bands)} was requested."
                )
            raw = ds.read(list(bands))
            src_profile = ds.profile.copy()
            src_transform = ds.transform
            src_crs = ds.crs
            src_nodata = ds.nodata
            src_dtype = str(ds.dtypes[0])
            src_band_count = ds.count
            src_bounds = [round(float(x), 3) for x in ds.bounds]
            height, width = ds.height, ds.width
            res_xy = [round(float(ds.res[0]), 3), round(float(ds.res[1]), 3)]

        tiles_y = math.ceil(height / TILE_SIZE)
        tiles_x = math.ceil(width / TILE_SIZE)
        total_tiles = max(1, tiles_y * tiles_x)

        update_job(
            jid,
            stage="preprocessing",
            message="Applying per-band 2nd–98th percentile normalization…",
            progress_pct=12.0,
            tiles_total=total_tiles,
        )
        image, valid_mask = _preprocess_image(raw, src_nodata)

        update_job(jid, stage="loading_model", message="Loading trained U-Net checkpoint…", progress_pct=18.0)
        model, device, ckpt_meta = load_model()
        import torch

        update_job(
            jid,
            stage="inferring",
            message=f"Running tiled U-Net inference (0/{total_tiles} tiles)…",
            progress_pct=20.0,
            tiles_done=0,
            tiles_total=total_tiles,
        )

        # Exact Cell 31 tiled inference (256x256, edge zero-padding, crop back), batched for speed
        prediction_map = np.full((height, width), NODATA_VALUE, dtype=np.uint8)
        coords = [(y, x) for y in range(0, height, TILE_SIZE) for x in range(0, width, TILE_SIZE)]
        done = 0

        def _flush_batch(batch_items):
            nonlocal done
            if not batch_items:
                return
            arr = np.stack([b[0] for b in batch_items], axis=0)
            tensor = torch.from_numpy(arr).to(device)
            logits = model(tensor)
            preds = torch.argmax(logits, dim=1).cpu().numpy().astype(np.uint8)
            for idx, (_, y0, x0, h0, w0, tv) in enumerate(batch_items):
                crop = preds[idx, :h0, :w0]
                crop[~tv] = NODATA_VALUE
                prediction_map[y0 : y0 + h0, x0 : x0 + w0] = crop
            done += len(batch_items)
            pct = 20.0 + (done / total_tiles) * 62.0
            update_job(
                jid,
                tiles_done=done,
                progress_pct=round(pct, 1),
                message=f"Running tiled U-Net inference ({done}/{total_tiles} tiles)…",
            )

        batch_buf = []
        with _MODEL_LOCK, torch.no_grad():
            for y, x in coords:
                h = min(TILE_SIZE, height - y)
                w = min(TILE_SIZE, width - x)
                tile_valid = valid_mask[y : y + h, x : x + w]
                if tile_valid.any():
                    tile = np.zeros((IN_CHANNELS, TILE_SIZE, TILE_SIZE), dtype=np.float32)
                    tile[:, :h, :w] = image[:, y : y + h, x : x + w]
                    batch_buf.append((tile, y, x, h, w, tile_valid))
                    if len(batch_buf) >= INFER_BATCH_SIZE:
                        _flush_batch(batch_buf)
                        batch_buf.clear()
                else:
                    done += 1
                    if done == total_tiles or done % max(1, total_tiles // 25) == 0:
                        pct = 20.0 + (done / total_tiles) * 62.0
                        update_job(
                            jid,
                            tiles_done=done,
                            progress_pct=round(pct, 1),
                            message=f"Running tiled U-Net inference ({done}/{total_tiles} tiles)…",
                        )
            _flush_batch(batch_buf)

        update_job(jid, stage="writing_raster", message="Writing georeferenced GeoTIFF prediction…", progress_pct=85.0)
        pred_id = uuid.uuid4().hex[:12]
        out_dir = PREDICTIONS_DIR / pred_id
        out_dir.mkdir(parents=True, exist_ok=True)
        pred_tif = out_dir / "prediction.tif"
        out_png = out_dir / "overlay.png"
        meta_path = out_dir / "meta.json"

        # Strip source profile tags incompatible with single-band uint8 LZW GeoTIFF
        out_profile = src_profile.copy()
        for key in ("photometric", "interleave", "blockxsize", "blockysize", "tiled", "alpha"):
            out_profile.pop(key, None)
        out_profile.update(
            driver="GTiff",
            count=1,
            dtype="uint8",
            nodata=NODATA_VALUE,
            compress="lzw",
            transform=src_transform,
            crs=src_crs,
            width=width,
            height=height,
        )
        if width >= 256 and height >= 256:
            out_profile["tiled"] = True
            out_profile["blockxsize"] = 256
            out_profile["blockysize"] = 256

        with rasterio.open(pred_tif, "w", **out_profile) as dst:
            dst.write(prediction_map, 1)
            dst.set_band_description(1, "U-Net Land Cover Class (0-8, nodata=255)")

        update_job(jid, stage="rendering_overlay", message="Rendering EPSG:3857 map overlay…", progress_pct=92.0)
        leaflet_bounds, bounds_wgs84, ov_w, ov_h = _render_prediction_overlay(pred_tif, out_png, max_size=max_overlay_size)

        update_job(jid, stage="computing_stats", message="Computing class-wise area statistics…", progress_pct=96.0)
        px_m2 = _pixel_area_m2(src_transform, src_crs, height=height)
        valid_preds = prediction_map[prediction_map != NODATA_VALUE]
        total_valid_px = int(valid_preds.size)
        counts = np.bincount(valid_preds.astype(np.int64), minlength=NUM_CLASSES) if total_valid_px else np.zeros(NUM_CLASSES, dtype=np.int64)

        class_stats = []
        built_up_stat = None
        for c in gis_data.LAND_COVER_CLASSES:
            px = int(counts[c["id"]])
            area_m2 = px * px_m2
            entry = {
                "class_id": c["id"],
                "name": c["name"],
                "color": c["color"],
                "pixels": px,
                "area_m2": round(area_m2, 2),
                "area_ha": round(area_m2 / 10_000.0, 3),
                "area_km2": round(area_m2 / 1_000_000.0, 4),
                "percentage": round(100.0 * px / total_valid_px, 2) if total_valid_px else 0.0,
            }
            class_stats.append(entry)
            if c["id"] == 6:
                built_up_stat = entry

        total_area_m2 = total_valid_px * px_m2
        elapsed_s = round(time.perf_counter() - t0, 2)
        result = {
            "prediction_id": pred_id,
            "job_id": jid,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_type": "live_unet_inference",
            "task_type": "multiclass_land_cover_segmentation",
            "supports_building_count": False,
            "input_filename": safe_name,
            "input_dtype": src_dtype,
            "input_band_count": src_band_count,
            "bands_used": list(bands),
            "expected_bands": list(EXPECTED_BAND_NAMES),
            "crs": str(src_crs),
            "transform": [round(float(v), 6) for v in src_transform[:6]],
            "bounds_native": {
                "left": src_bounds[0],
                "bottom": src_bounds[1],
                "right": src_bounds[2],
                "top": src_bounds[3],
            },
            "bounds_wgs84": bounds_wgs84,
            "width": width,
            "height": height,
            "resolution": res_xy,
            "pixel_area_m2": round(px_m2, 3),
            "tiles_processed": total_tiles,
            "valid_pixels": total_valid_px,
            "nodata_pixels": int(prediction_map.size - total_valid_px),
            "total_area_m2": round(total_area_m2, 2),
            "total_area_ha": round(total_area_m2 / 10_000.0, 3),
            "total_area_km2": round(total_area_m2 / 1_000_000.0, 4),
            "built_up_area": built_up_stat,
            "leaflet_bounds": leaflet_bounds,
            "overlay_size": {"width": ov_w, "height": ov_h},
            "detail_url": f"/api/model/predictions/{pred_id}",
            "stats_url": f"/api/model/predictions/{pred_id}/statistics",
            "overlay_url": f"/api/model/predictions/{pred_id}/overlay.png",
            "raster_url": f"/api/model/predictions/{pred_id}/raster",
            "raster_tif_url": f"/api/model/predictions/{pred_id}/raster.tif",
            "inference_seconds": elapsed_s,
            "device": device,
            "model": {
                "library": "segmentation_models_pytorch",
                "architecture": "Unet",
                "encoder_name": "resnet34",
                "in_channels": IN_CHANNELS,
                "classes": NUM_CLASSES,
                "checkpoint": gis_data.MODEL_CHECKPOINT,
                "epoch": ckpt_meta.get("epoch"),
                "val_loss": ckpt_meta.get("val_loss"),
                "val_iou_pct": ckpt_meta.get("val_iou_pct"),
            },
            "model_epoch": ckpt_meta.get("epoch"),
            "classes": class_stats,
            "legend": [
                {"value": c["id"], "label": c["name"], "color": c["color"], "transparent": False}
                for c in gis_data.LAND_COVER_CLASSES
            ],
        }
        meta_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        update_job(
            jid,
            status="completed",
            stage="completed",
            message=f"Prediction completed in {elapsed_s}s.",
            progress_pct=100.0,
            tiles_done=total_tiles,
            prediction_id=pred_id,
        )
        return result
    except Exception as e:
        update_job(jid, status="failed", stage="failed", message=str(e), error=str(e))
        raise


def safe_prediction_file(pred_id: str, filename: str) -> Optional[Path]:
    if not _ID_RE.match(pred_id or ""):
        return None
    if filename not in ("overlay.png", "prediction.tif", "meta.json"):
        return None
    path = (PREDICTIONS_DIR / pred_id / filename).resolve()
    try:
        path.relative_to(PREDICTIONS_DIR.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


def get_prediction(pred_id: str) -> Optional[dict[str, Any]]:
    path = safe_prediction_file(pred_id, "meta.json")
    if path is None:
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def get_prediction_statistics(pred_id: str) -> Optional[dict[str, Any]]:
    meta = get_prediction(pred_id)
    if meta is None:
        return None
    return {
        "prediction_id": meta["prediction_id"],
        "created_at": meta.get("created_at"),
        "source_type": meta.get("source_type", "live_unet_inference"),
        "task_type": meta.get("task_type", "multiclass_land_cover_segmentation"),
        "supports_building_count": False,
        "input_filename": meta.get("input_filename"),
        "crs": meta.get("crs"),
        "width": meta.get("width"),
        "height": meta.get("height"),
        "resolution": meta.get("resolution"),
        "pixel_area_m2": meta.get("pixel_area_m2"),
        "valid_pixels": meta.get("valid_pixels"),
        "nodata_pixels": meta.get("nodata_pixels"),
        "total_area_m2": meta.get("total_area_m2"),
        "total_area_ha": meta.get("total_area_ha"),
        "total_area_km2": meta.get("total_area_km2"),
        "built_up_area": meta.get("built_up_area"),
        "model": meta.get("model"),
        "classes": meta.get("classes", []),
        "note": (
            "Pixel-level class statistics computed strictly from live U-Net prediction output. "
            "Built-up Area / Settlements (class 6) is reported as area, not discrete building count."
        ),
    }


def list_predictions(limit: int = 20) -> list[dict[str, Any]]:
    if not PREDICTIONS_DIR.is_dir():
        return []
    metas = []
    for p in PREDICTIONS_DIR.glob("*/meta.json"):
        try:
            metas.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    metas.sort(key=lambda m: m.get("created_at", ""), reverse=True)
    return metas[:limit]
