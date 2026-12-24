"""Live U-Net inference service matching backend/model/U-Net_Training.ipynb exactly.

Verified architecture & preprocessing:
  - Model: segmentation_models_pytorch.Unet(
        encoder_name="resnet34", encoder_weights=None,
        in_channels=4, classes=9, activation=None
    )
  - Checkpoint: backend/model/Jammu_U-Net_Best_Model.pth (epoch 37, val_loss 0.3738)
  - Input bands (4): ('B2', 'B3', 'B4', 'B8') = Blue, Green, Red, NIR
  - Normalization: per-band 2nd-98th percentile stretch over valid finite pixels,
    clipped to [0, 1]; invalid/nodata pixels set to 0.0
  - Tiling: 256x256 non-overlapping tiles, edge zero-padded, cropped back
  - Output: uint8 single-band class IDs 0..8, nodata=255, LZW GeoTIFF + EPSG:3857 RGBA PNG

All live predictions are saved separately under backend/data/predictions/<id>/ so the
original checkpoint, existing rasters, and verified vector layers are never modified.
"""

from __future__ import annotations

import json
import re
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
NUM_CLASSES = 9
IN_CHANNELS = 4
NODATA_VALUE = 255
DEFAULT_BANDS = (1, 2, 3, 4)
EXPECTED_BAND_NAMES = ("B2 (Blue)", "B3 (Green)", "B4 (Red)", "B8 (NIR)")
PREDICTIONS_DIR = settings.DATA_DIR / "predictions"
_PRED_ID_RE = re.compile(r"^[a-f0-9]{12}$")

# Verified test metrics recorded directly in U-Net_Training.ipynb (Cells 25 & 27)
NOTEBOOK_TEST_METRICS = {
    "source_notebook": "U-Net_Training.ipynb",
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


def _checkpoint_path() -> Path:
    return settings.MODEL_DIR / gis_data.MODEL_CHECKPOINT


def _read_checkpoint_summary() -> dict[str, Any]:
    path = _checkpoint_path()
    return {
        "filename": gis_data.MODEL_CHECKPOINT,
        "exists": path.is_file(),
        "size_bytes": path.stat().st_size if path.is_file() else 0,
    }


def load_model(force: bool = False) -> tuple[Any, str, dict[str, Any]]:
    """Lazily load and cache the trained SMP U-Net checkpoint on CPU (or CUDA if available)."""
    global _MODEL, _DEVICE, _CKPT_META, _LOAD_ERROR

    with _MODEL_LOCK:
        if _MODEL is not None and not force:
            return _MODEL, _DEVICE, _CKPT_META

        ckpt_path = _checkpoint_path()
        if not ckpt_path.is_file():
            _LOAD_ERROR = f"Checkpoint not found at {ckpt_path}."
            raise FileNotFoundError(_LOAD_ERROR)

        try:
            import torch
            import segmentation_models_pytorch as smp
        except ImportError as e:
            _LOAD_ERROR = f"Missing ML dependency: {e}. Install torch and segmentation-models-pytorch."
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
            state_dict = ckpt["model_state_dict"] if isinstance(ckpt, dict) and "model_state_dict" in ckpt else ckpt
            model.load_state_dict(state_dict, strict=True)
            model.to(device)
            model.eval()

            meta: dict[str, Any] = {
                "torch_version": torch.__version__,
                "smp_version": smp.__version__,
                "device": device,
                "parameters": sum(p.numel() for p in model.parameters()),
            }
            if isinstance(ckpt, dict):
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


def get_model_status() -> dict[str, Any]:
    """Return model availability, exact architecture/preprocessing specs, and metrics."""
    ckpt_info = _read_checkpoint_summary()
    classes = [
        {
            **c,
            "test_iou_pct": NOTEBOOK_TEST_METRICS["class_iou_pct"].get(c["id"]),
        }
        for c in gis_data.LAND_COVER_CLASSES
    ]
    return {
        "checkpoint": ckpt_info,
        "loaded": _MODEL is not None,
        "device": _DEVICE,
        "load_error": _LOAD_ERROR,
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
        },
        "checkpoint_metadata": _CKPT_META if _CKPT_META else None,
        "evaluation": NOTEBOOK_TEST_METRICS,
        "classes": classes,
    }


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


def _preprocess_image(arr: np.ndarray, src_nodata: Optional[float]) -> tuple[np.ndarray, np.ndarray]:
    """Exact Cell 9 preprocessing from U-Net_Training.ipynb."""
    image = arr.astype(np.float32, copy=True)
    valid_mask = np.all(np.isfinite(image), axis=0)
    if src_nodata is not None and np.isfinite(src_nodata):
        valid_mask &= np.all(image != float(src_nodata), axis=0)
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


def _pixel_area_m2(transform, crs) -> float:
    c = CRS.from_user_input(crs)
    if c.is_geographic:
        lat = Transformer.from_crs(c, 4326, always_xy=True).transform(transform.c, transform.f)[1]
        return float(abs(transform.a) * 111320.0 * np.cos(np.radians(lat)) * abs(transform.e) * 110540.0)
    return float(abs(transform.a * transform.e))


def _render_prediction_overlay(pred_tif: Path, out_png: Path, max_size: int = 1200) -> tuple[list[list[float]], int, int]:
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

    rgba = lut[dst]
    rgba[dst == NODATA_VALUE, 3] = 0
    Image.fromarray(rgba, mode="RGBA").save(out_png, format="PNG", optimize=True, compress_level=6)
    return leaflet_bounds, out_w, out_h


def predict_geotiff(
    input_path: Path,
    original_filename: str = "upload.tif",
    bands: tuple[int, int, int, int] = DEFAULT_BANDS,
    max_overlay_size: int = 1200,
) -> dict[str, Any]:
    """Run exact tiled 256x256 U-Net inference on a 4-band Sentinel-2 GeoTIFF."""
    import torch

    t0 = time.perf_counter()

    # Validate raster metadata & read requested 4 bands
    try:
        ds = rasterio.open(input_path)
    except Exception:
        raise ValueError("Uploaded file could not be opened as a GeoTIFF.")

    with ds:
        if ds.crs is None:
            raise ValueError("Uploaded GeoTIFF has no CRS / georeferencing.")
        if ds.count < max(bands):
            raise ValueError(
                f"Raster has {ds.count} band(s); U-Net requires 4 Sentinel-2 bands (B2, B3, B4, B8) and band index {max(bands)} was requested."
            )
        raw = ds.read(list(bands))
        src_profile = ds.profile.copy()
        src_transform = ds.transform
        src_crs = ds.crs
        src_nodata = ds.nodata
        height, width = ds.height, ds.width
        res_xy = [round(float(ds.res[0]), 3), round(float(ds.res[1]), 3)]

    image, valid_mask = _preprocess_image(raw, src_nodata)

    model, device, ckpt_meta = load_model()

    # Exact Cell 31 tiled inference (256x256, edge zero-padding, crop back)
    prediction_map = np.full((height, width), NODATA_VALUE, dtype=np.uint8)
    with _MODEL_LOCK, torch.no_grad():
        for y in range(0, height, TILE_SIZE):
            for x in range(0, width, TILE_SIZE):
                h = min(TILE_SIZE, height - y)
                w = min(TILE_SIZE, width - x)
                tile = np.zeros((IN_CHANNELS, TILE_SIZE, TILE_SIZE), dtype=np.float32)
                tile[:, :h, :w] = image[:, y : y + h, x : x + w]
                tensor = torch.from_numpy(tile).unsqueeze(0).to(device)
                logits = model(tensor)
                pred = torch.argmax(logits, dim=1)[0].cpu().numpy().astype(np.uint8)
                crop = pred[:h, :w]
                crop[~valid_mask[y : y + h, x : x + w]] = NODATA_VALUE
                prediction_map[y : y + h, x : x + w] = crop

    pred_id = uuid.uuid4().hex[:12]
    out_dir = PREDICTIONS_DIR / pred_id
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_tif = out_dir / "prediction.tif"
    out_png = out_dir / "overlay.png"
    meta_path = out_dir / "meta.json"

    out_profile = src_profile.copy()
    out_profile.update(
        driver="GTiff",
        count=1,
        dtype="uint8",
        nodata=NODATA_VALUE,
        compress="lzw",
    )
    with rasterio.open(pred_tif, "w", **out_profile) as dst:
        dst.write(prediction_map, 1)

    leaflet_bounds, ov_w, ov_h = _render_prediction_overlay(pred_tif, out_png, max_size=max_overlay_size)

    # Class-wise statistics from actual predicted pixels
    px_m2 = _pixel_area_m2(src_transform, src_crs)
    valid_preds = prediction_map[prediction_map != NODATA_VALUE]
    total_valid_px = int(valid_preds.size)
    counts = np.bincount(valid_preds.astype(np.int64), minlength=NUM_CLASSES) if total_valid_px else np.zeros(NUM_CLASSES, dtype=np.int64)

    class_stats = []
    for c in gis_data.LAND_COVER_CLASSES:
        px = int(counts[c["id"]])
        area_m2 = px * px_m2
        class_stats.append({
            "class_id": c["id"],
            "name": c["name"],
            "color": c["color"],
            "pixels": px,
            "area_ha": round(area_m2 / 10_000.0, 3),
            "area_km2": round(area_m2 / 1_000_000.0, 4),
            "percentage": round(100.0 * px / total_valid_px, 2) if total_valid_px else 0.0,
        })

    elapsed_s = round(time.perf_counter() - t0, 2)
    result = {
        "prediction_id": pred_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "input_filename": original_filename,
        "bands_used": list(bands),
        "expected_bands": list(EXPECTED_BAND_NAMES),
        "crs": str(src_crs),
        "width": width,
        "height": height,
        "resolution": res_xy,
        "valid_pixels": total_valid_px,
        "nodata_pixels": int(prediction_map.size - total_valid_px),
        "total_area_km2": round(total_valid_px * px_m2 / 1_000_000.0, 4),
        "leaflet_bounds": leaflet_bounds,
        "overlay_size": {"width": ov_w, "height": ov_h},
        "overlay_url": f"/api/model/predictions/{pred_id}/overlay.png",
        "raster_url": f"/api/model/predictions/{pred_id}/raster.tif",
        "inference_seconds": elapsed_s,
        "device": device,
        "model_epoch": ckpt_meta.get("epoch"),
        "classes": class_stats,
        "legend": [
            {"value": c["id"], "label": c["name"], "color": c["color"], "transparent": False}
            for c in gis_data.LAND_COVER_CLASSES
        ],
    }
    meta_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def safe_prediction_file(pred_id: str, filename: str) -> Optional[Path]:
    if not _PRED_ID_RE.match(pred_id or ""):
        return None
    if filename not in ("overlay.png", "prediction.tif", "meta.json"):
        return None
    path = (PREDICTIONS_DIR / pred_id / filename).resolve()
    try:
        path.relative_to(PREDICTIONS_DIR.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


def list_predictions(limit: int = 10) -> list[dict[str, Any]]:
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
