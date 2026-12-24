"""FastAPI routes for live U-Net Sentinel-2 land-cover inference."""

import os
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from .. import settings, unet_service

UPLOAD_TMP_DIR = settings.DATA_DIR / ".upload_tmp"

router = APIRouter(prefix="/api/model", tags=["unet-inference"])


@router.get("/status")
def model_status(preload: bool = Query(False, description="Set true to eagerly load the checkpoint into memory.")):
    if preload:
        try:
            unet_service.load_model()
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))
        except Exception as e:
            raise HTTPException(500, f"Failed to load U-Net checkpoint: {e}")
    return unet_service.get_model_status()


@router.post("/predict")
def predict_land_cover(
    image: UploadFile = File(..., description="4-band Sentinel-2 GeoTIFF (B2, B3, B4, B8)"),
    bands: str = Form("1,2,3,4", description="Comma-separated 1-based band indices for B2,B3,B4,B8"),
    max_overlay_size: int = Form(1200, description="Max pixel dimension for the Leaflet PNG overlay"),
):
    try:
        band_order = unet_service.parse_band_order(bands)
    except ValueError as e:
        raise HTTPException(400, str(e))

    UPLOAD_TMP_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(image.filename or "upload.tif").suffix or ".tif"
    fd, tmp_path = tempfile.mkstemp(suffix=suffix, dir=str(UPLOAD_TMP_DIR))
    try:
        with os.fdopen(fd, "wb") as f:
            shutil.copyfileobj(image.file, f)
        return unet_service.predict_geotiff(
            Path(tmp_path),
            original_filename=image.filename or "upload.tif",
            bands=band_order,
            max_overlay_size=max_overlay_size,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


@router.get("/predictions")
def list_predictions(limit: int = Query(10, ge=1, le=50)):
    return {"predictions": unet_service.list_predictions(limit=limit)}


@router.get("/predictions/{pred_id}/overlay.png")
def get_prediction_overlay(pred_id: str):
    path = unet_service.safe_prediction_file(pred_id, "overlay.png")
    if path is None:
        raise HTTPException(404, f"Prediction overlay '{pred_id}' not found.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/predictions/{pred_id}/raster.tif")
def download_prediction_raster(pred_id: str):
    path = unet_service.safe_prediction_file(pred_id, "prediction.tif")
    if path is None:
        raise HTTPException(404, f"Prediction GeoTIFF '{pred_id}' not found.")
    return FileResponse(
        path,
        media_type="image/tiff",
        filename=f"Jammu_UNet_Prediction_{pred_id}.tif",
    )
