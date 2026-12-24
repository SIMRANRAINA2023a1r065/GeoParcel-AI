"""FastAPI routes exposing Jammu District GIS statistics, visuals, reports,
and (in Stage 3) raster metadata & georeferenced overlays."""

import json

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response

from .. import gis_data, raster_service, report, settings

router = APIRouter(prefix="/api/gis", tags=["jammu-gis"])


@router.get("/overview")
def gis_overview():
    return gis_data.get_overview()


@router.get("/rasters")
def list_rasters(max_size: int = Query(raster_service.DEFAULT_MAX_SIZE, ge=256, le=2400)):
    try:
        return raster_service.list_rasters(max_size=max_size)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/rasters/{raster_id}/meta")
def get_raster_meta(
    raster_id: str,
    max_size: int = Query(raster_service.DEFAULT_MAX_SIZE, ge=256, le=2400),
):
    try:
        return raster_service.get_raster_meta(raster_id, max_size=max_size)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/rasters/{raster_id}/overlay.png")
def get_raster_overlay(
    raster_id: str,
    max_size: int = Query(raster_service.DEFAULT_MAX_SIZE, ge=256, le=2400),
):
    try:
        png_bytes, meta = raster_service.render_overlay_png(raster_id, max_size=max_size)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Leaflet-Bounds": json.dumps(meta["leaflet_bounds"]),
            "X-Overlay-Size": f"{meta['width']}x{meta['height']}",
        },
    )


@router.get("/stats/land-cover")
def stats_land_cover():
    return gis_data.get_land_cover_stats()


@router.get("/stats/change-detection")
def stats_change_detection():
    return gis_data.get_change_detection_stats()


@router.get("/stats/built-up")
def stats_built_up():
    return gis_data.get_built_up_stats()


@router.get("/stats/vegetation")
def stats_vegetation():
    return gis_data.get_vegetation_stats()


@router.get("/stats/summary")
def stats_summary():
    return gis_data.get_project_summary()


@router.get("/stats/spatial-summary")
def stats_spatial_summary(window: str = Query("all")):
    return report.compute_report_data(window=window)


@router.get("/files")
def list_files():
    return gis_data.list_downloadable_files()


@router.get("/visuals/{filename}")
def get_visual(filename: str):
    path = gis_data.safe_file_in_dir(
        settings.REPORTS_DIR, filename, gis_data.ALLOWED_VISUAL_EXTS
    )
    if path is None:
        raise HTTPException(404, f"Visual file '{filename}' not found.")
    return FileResponse(path)


@router.get("/reports/{filename}")
def download_report(filename: str):
    path = gis_data.safe_file_in_dir(
        settings.REPORTS_DIR, filename, gis_data.ALLOWED_REPORT_EXTS
    )
    if path is None:
        raise HTTPException(404, f"Report file '{filename}' not found.")
    return FileResponse(path, filename=path.name)


@router.get("/statistics/{filename}")
def download_statistic_csv(filename: str):
    path = gis_data.safe_file_in_dir(
        settings.STATS_DIR, filename, gis_data.ALLOWED_STATS_EXTS
    )
    if path is None:
        raise HTTPException(404, f"Statistics CSV '{filename}' not found.")
    return FileResponse(path, media_type="text/csv", filename=path.name)
