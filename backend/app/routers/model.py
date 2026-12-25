"""FastAPI routes for live U-Net Sentinel-2 land-cover inference."""

import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from .. import settings, unet_service

UPLOAD_TMP_DIR = settings.DATA_DIR / ".upload_tmp"

router = APIRouter(prefix="/api/model", tags=["unet-inference"])


def _save_temp_upload(image: UploadFile) -> Path:
    filename = unet_service.sanitize_filename(image.filename)
    ext = Path(filename).suffix.lower()
    if ext not in unet_service.ALLOWED_RASTER_EXTS:
        raise HTTPException(
            400,
            f"Unsupported file format '{ext or 'none'}'. Upload a GeoTIFF ({', '.join(sorted(unet_service.ALLOWED_RASTER_EXTS))}).",
        )
    UPLOAD_TMP_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix=ext, dir=str(UPLOAD_TMP_DIR))
    total = 0
    try:
        with os.fdopen(fd, "wb") as f:
            while True:
                chunk = image.file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > unet_service.MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        413,
                        f"Uploaded file exceeds the {unet_service.MAX_UPLOAD_MB} MB limit.",
                    )
                f.write(chunk)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise
    if total <= 0:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise HTTPException(400, "Uploaded file is empty.")
    return Path(tmp_path)


@router.get("/status")
def model_status(
    preload: bool = Query(False, description="Set true to eagerly load the checkpoint into memory."),
):
    if preload:
        try:
            unet_service.load_model()
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))
        except Exception as e:
            raise HTTPException(500, f"Failed to load U-Net checkpoint: {e}")
    return unet_service.get_model_status()


@router.get("/info")
def model_info():
    """Return exact U-Net architecture, preprocessing, training config, and checkpoint details."""
    return unet_service.get_model_info()


@router.post("/upload")
def upload_satellite_image(
    image: UploadFile = File(..., description="4-band Sentinel-2 GeoTIFF (B2, B3, B4, B8)"),
    bands: str = Form("1,2,3,4", description="Comma-separated 1-based band indices for B2,B3,B4,B8"),
):
    """Validate and stage a satellite GeoTIFF safely under backend/data/uploads/."""
    try:
        band_order = unet_service.parse_band_order(bands)
    except ValueError as e:
        raise HTTPException(400, str(e))

    tmp_path = _save_temp_upload(image)
    try:
        return unet_service.save_and_validate_upload(
            tmp_path,
            original_filename=image.filename or "upload.tif",
            bands=band_order,
        )
    except ValueError as e:
        if tmp_path.exists():
            os.remove(tmp_path)
        raise HTTPException(400, str(e))
    except Exception as e:
        if tmp_path.exists():
            os.remove(tmp_path)
        raise HTTPException(500, f"Upload validation failed: {e}")


@router.post("/predict")
def predict_land_cover(
    image: Optional[UploadFile] = File(None, description="4-band Sentinel-2 GeoTIFF (B2, B3, B4, B8)"),
    upload_id: Optional[str] = Form(None, description="Previously uploaded image ID from POST /api/model/upload"),
    bands: str = Form("1,2,3,4", description="Comma-separated 1-based band indices for B2,B3,B4,B8"),
    max_overlay_size: int = Form(1200, description="Max pixel dimension for the Leaflet PNG overlay"),
    job_id: Optional[str] = Form(None, description="Optional client job ID for progress polling"),
):
    """Run real tiled U-Net inference on either an uploaded GeoTIFF or a staged upload_id."""
    try:
        band_order = unet_service.parse_band_order(bands)
    except ValueError as e:
        raise HTTPException(400, str(e))

    if image is None and not upload_id:
        raise HTTPException(400, "Provide either an 'image' GeoTIFF file or an 'upload_id' from /api/model/upload.")

    tmp_path: Optional[Path] = None
    try:
        if image is not None:
            tmp_path = _save_temp_upload(image)
            target_path = tmp_path
            orig_name = image.filename or "upload.tif"
        else:
            target_path, upload_meta = unet_service.resolve_upload(upload_id or "")
            orig_name = upload_meta.get("original_filename", f"{upload_id}.tif")

        jid = unet_service.init_job(job_id, filename=orig_name)
        return unet_service.predict_geotiff(
            target_path,
            original_filename=orig_name,
            bands=band_order,
            max_overlay_size=max_overlay_size,
            job_id=jid,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    finally:
        if tmp_path is not None:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.get("/jobs/{job_id}")
def get_job_progress(job_id: str):
    """Return live progress for a running or completed U-Net inference job."""
    job = unet_service.get_job(job_id)
    if job is None:
        raise HTTPException(404, f"Inference job '{job_id}' not found.")
    return job


@router.get("/predictions")
def list_predictions(limit: int = Query(20, ge=1, le=50)):
    items = unet_service.list_predictions(limit=limit)
    return {"count": len(items), "predictions": items}


@router.get("/predictions/{pred_id}")
def get_prediction_detail(pred_id: str):
    meta = unet_service.get_prediction(pred_id)
    if meta is None:
        raise HTTPException(404, f"Prediction '{pred_id}' not found.")
    return meta


@router.get("/predictions/{pred_id}/statistics")
def get_prediction_statistics(pred_id: str):
    stats = unet_service.get_prediction_statistics(pred_id)
    if stats is None:
        raise HTTPException(404, f"Prediction statistics for '{pred_id}' not found.")
    return stats


@router.get("/predictions/{pred_id}/overlay.png")
def get_prediction_overlay(pred_id: str):
    path = unet_service.safe_prediction_file(pred_id, "overlay.png")
    if path is None:
        raise HTTPException(404, f"Prediction overlay '{pred_id}' not found.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/predictions/{pred_id}/raster")
@router.get("/predictions/{pred_id}/raster.tif", include_in_schema=False)
def download_prediction_raster(pred_id: str):
    path = unet_service.safe_prediction_file(pred_id, "prediction.tif")
    if path is None:
        raise HTTPException(404, f"Prediction GeoTIFF '{pred_id}' not found.")
    return FileResponse(
        path,
        media_type="image/tiff",
        filename=f"Jammu_UNet_Prediction_{pred_id}.tif",
    )
