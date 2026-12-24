"""Raster metadata and georeferenced RGBA PNG overlay service for Leaflet.

Warps source rasters (EPSG:32643) to Web Mercator (EPSG:3857) using nearest-neighbor
resampling so discrete class IDs are never blended and Leaflet ImageOverlay aligns
without UTM grid-convergence rotation skew.
"""

from __future__ import annotations

import hashlib
import io
import json
import threading
from pathlib import Path
from typing import Any, Optional

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds

from . import gis_data, settings

DEFAULT_MAX_SIZE = 1400
MIN_MAX_SIZE = 256
MAX_MAX_SIZE = 2400
CACHE_VERSION = "v1"
CACHE_DIR = settings.DATA_DIR / ".overlay_cache"
_LOCK = threading.Lock()


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _build_lut(legend: list[dict[str, Any]]) -> np.ndarray:
    """Build a 256x4 uint8 RGBA lookup table (transparent by default)."""
    lut = np.zeros((256, 4), dtype=np.uint8)
    for item in legend:
        val = int(item["value"])
        if 0 <= val <= 255:
            r, g, b = _hex_to_rgb(item["color"])
            a = int(item.get("alpha", 255))
            lut[val] = (r, g, b, a)
    return lut


LAND_COVER_LEGEND = [
    {"value": c["id"], "label": c["name"], "color": c["color"], "alpha": 255}
    for c in gis_data.LAND_COVER_CLASSES
]

RASTER_SPECS: list[dict[str, Any]] = [
    {
        "id": "land_cover_clipped",
        "title": "U-Net Land Cover (District Clipped)",
        "short_title": "Land Cover (Clipped)",
        "filename": gis_data.FILES_RASTERS["land_cover_clipped"],
        "group": "land_cover",
        "description": "9-class Dynamic World land-cover prediction clipped to Jammu District boundary.",
        "default_visible": True,
        "default_opacity": 0.78,
        "z_order": 1,
        "legend": LAND_COVER_LEGEND,
    },
    {
        "id": "land_cover_prediction",
        "title": "U-Net Land Cover (Full Prediction)",
        "short_title": "Land Cover (Full)",
        "filename": gis_data.FILES_RASTERS["land_cover_prediction"],
        "group": "land_cover",
        "description": "Full unclipped U-Net land-cover prediction raster from Sentinel-2 imagery.",
        "default_visible": False,
        "default_opacity": 0.78,
        "z_order": 0,
        "legend": LAND_COVER_LEGEND,
    },
    {
        "id": "land_cover_change",
        "title": "Land-Cover Change (2024–2025)",
        "short_title": "LC Change 2024–25",
        "filename": gis_data.FILES_RASTERS["land_cover_change"],
        "group": "change",
        "description": "Binary land-cover transition map showing areas that changed between 2024 and 2025.",
        "default_visible": False,
        "default_opacity": 0.85,
        "z_order": 2,
        "legend": [
            {"value": 1, "label": "Changed (2024 → 2025)", "color": "#EF4444", "alpha": 245},
            {"value": 0, "label": "No Change", "color": "#CBD5E1", "alpha": 80},
        ],
    },
    {
        "id": "built_up_expansion",
        "title": "Built-up Expansion (2024–2025)",
        "short_title": "Built-up Expansion",
        "filename": gis_data.FILES_RASTERS["built_up_expansion"],
        "group": "urban",
        "description": "New built-up expansion, loss, and persistent settlements (2024–2025).",
        "default_visible": False,
        "default_opacity": 0.88,
        "z_order": 3,
        "legend": [
            {"value": 1, "label": "New Built-up (Expansion)", "color": "#F97316", "alpha": 250},
            {"value": 2, "label": "Built-up Loss / Converted", "color": "#A855F7", "alpha": 235},
            {"value": 3, "label": "Persistent Built-up", "color": "#991B1B", "alpha": 210},
            {"value": 0, "label": "Other / Non-Built-up (transparent)", "color": "#CBD5E1", "alpha": 0},
        ],
    },
    {
        "id": "vegetation_change",
        "title": "Vegetation Change (2024–2025)",
        "short_title": "Vegetation Change",
        "filename": gis_data.FILES_RASTERS["vegetation_change"],
        "group": "vegetation",
        "description": "Vegetation gain, loss, persistent vegetation, and persistent non-vegetation.",
        "default_visible": False,
        "default_opacity": 0.82,
        "z_order": 4,
        "legend": [
            {"value": 1, "label": "Vegetation Gain", "color": "#16A34A", "alpha": 245},
            {"value": 2, "label": "Vegetation Loss", "color": "#DC2626", "alpha": 245},
            {"value": 3, "label": "Persistent Vegetation", "color": "#166534", "alpha": 185},
            {"value": 0, "label": "Persistent Non-Vegetation", "color": "#CBD5E1", "alpha": 65},
        ],
    },
]
SPEC_BY_ID = {s["id"]: s for s in RASTER_SPECS}

# NDVI Change has no GeoTIFF in backend/rasters/; expose the real Matplotlib figure honestly.
NDVI_FIGURE_SPEC = {
    "id": "ndvi_change",
    "title": "NDVI Change (2024–2025)",
    "short_title": "NDVI Change",
    "filename": gis_data.FILES_VISUALS["ndvi_change_map"],
    "group": "vegetation",
    "kind": "figure",
    "georeferenced": False,
    "description": "Actual NDVI change figure (2024–2025). No NDVI Change GeoTIFF is present in backend/rasters/, so it is displayed as a source map figure rather than stretched onto estimated coordinates.",
    "image_url": f"/api/gis/visuals/{gis_data.FILES_VISUALS['ndvi_change_map']}",
    "legend": [
        {"value": "increase", "label": "NDVI Increase (see figure colorbar)", "color": "#1A9850", "alpha": 255},
        {"value": "stable", "label": "Stable NDVI", "color": "#FFFFBF", "alpha": 255},
        {"value": "decrease", "label": "NDVI Decrease", "color": "#D73027", "alpha": 255},
    ],
}


def clamp_max_size(max_size: int) -> int:
    return max(MIN_MAX_SIZE, min(MAX_MAX_SIZE, int(max_size)))


def _raster_path(spec: dict[str, Any]) -> Path:
    return settings.RASTERS_DIR / spec["filename"]


def _cache_paths(raster_id: str, max_size: int, mtime_ns: int) -> tuple[Path, Path]:
    key_raw = f"{CACHE_VERSION}:{raster_id}:{max_size}:{mtime_ns}"
    key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]
    base = CACHE_DIR / f"{raster_id}_{max_size}_{key}"
    return base.with_suffix(".png"), base.with_suffix(".json")


def _compute_warp_geometry(ds: rasterio.DatasetReader, max_size: int):
    """Calculate target EPSG:3857 affine transform, shape, and WGS84 Leaflet bounds."""
    if ds.crs is None:
        raise ValueError("Raster has no CRS / georeferencing.")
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
    b_3857 = array_bounds(out_h, out_w, out_tr)
    west, south, east, north = transform_bounds("EPSG:3857", "EPSG:4326", *b_3857)
    leaflet_bounds = [[round(south, 6), round(west, 6)], [round(north, 6), round(east, 6)]]
    bounds_wgs84 = {
        "west": round(west, 6),
        "south": round(south, 6),
        "east": round(east, 6),
        "north": round(north, 6),
    }
    return out_tr, out_w, out_h, bounds_wgs84, leaflet_bounds


def get_raster_meta(raster_id: str, max_size: int = DEFAULT_MAX_SIZE) -> dict[str, Any]:
    if raster_id == NDVI_FIGURE_SPEC["id"]:
        p = settings.REPORTS_DIR / NDVI_FIGURE_SPEC["filename"]
        return {
            **NDVI_FIGURE_SPEC,
            "available": p.is_file(),
            "size_bytes": p.stat().st_size if p.is_file() else 0,
        }

    spec = SPEC_BY_ID.get(raster_id)
    if spec is None:
        raise KeyError(f"Unknown raster '{raster_id}'.")

    path = _raster_path(spec)
    max_size = clamp_max_size(max_size)
    base_meta = {
        "id": spec["id"],
        "title": spec["title"],
        "short_title": spec["short_title"],
        "filename": spec["filename"],
        "group": spec["group"],
        "kind": "geotiff",
        "georeferenced": True,
        "description": spec["description"],
        "default_visible": spec["default_visible"],
        "default_opacity": spec["default_opacity"],
        "z_order": spec["z_order"],
        "legend": [
            {"value": i["value"], "label": i["label"], "color": i["color"], "transparent": i.get("alpha", 255) == 0}
            for i in spec["legend"]
        ],
        "available": path.is_file(),
    }
    if not path.is_file():
        return base_meta

    with rasterio.open(path) as ds:
        _, out_w, out_h, bounds_wgs84, leaflet_bounds = _compute_warp_geometry(ds, max_size)
        native_bounds = [round(float(x), 2) for x in ds.bounds]
        return {
            **base_meta,
            "size_bytes": path.stat().st_size,
            "crs": str(ds.crs),
            "display_crs": "EPSG:3857",
            "dtype": str(ds.dtypes[0]),
            "band_count": ds.count,
            "nodata": None if ds.nodata is None else float(ds.nodata),
            "width": ds.width,
            "height": ds.height,
            "resolution": [round(float(ds.res[0]), 3), round(float(ds.res[1]), 3)],
            "bounds_native": {
                "left": native_bounds[0],
                "bottom": native_bounds[1],
                "right": native_bounds[2],
                "top": native_bounds[3],
            },
            "bounds_wgs84": bounds_wgs84,
            "leaflet_bounds": leaflet_bounds,
            "overlay_size": {"width": out_w, "height": out_h},
            "overlay_url": f"/api/gis/rasters/{spec['id']}/overlay.png?max_size={max_size}",
        }


def list_rasters(max_size: int = DEFAULT_MAX_SIZE) -> dict[str, Any]:
    items = [get_raster_meta(s["id"], max_size=max_size) for s in RASTER_SPECS]
    ndvi_meta = get_raster_meta(NDVI_FIGURE_SPEC["id"], max_size=max_size)

    # Combined WGS84 envelope across all available georeferenced rasters
    bounds_list = [i["bounds_wgs84"] for i in items if i.get("bounds_wgs84")]
    combined_leaflet_bounds = None
    if bounds_list:
        south = min(b["south"] for b in bounds_list)
        west = min(b["west"] for b in bounds_list)
        north = max(b["north"] for b in bounds_list)
        east = max(b["east"] for b in bounds_list)
        combined_leaflet_bounds = [[south, west], [north, east]]

    return {
        "rasters": items,
        "figures": [ndvi_meta],
        "combined_leaflet_bounds": combined_leaflet_bounds,
        "default_max_size": clamp_max_size(max_size),
    }


def render_overlay_png(
    raster_id: str, max_size: int = DEFAULT_MAX_SIZE
) -> tuple[bytes, dict[str, Any]]:
    """Render (or load cached) EPSG:3857-warped RGBA PNG overlay for `raster_id`."""
    spec = SPEC_BY_ID.get(raster_id)
    if spec is None:
        raise KeyError(f"Unknown raster '{raster_id}'.")

    path = _raster_path(spec)
    if not path.is_file():
        raise FileNotFoundError(f"Raster file '{spec['filename']}' not found.")

    max_size = clamp_max_size(max_size)
    mtime_ns = path.stat().st_mtime_ns
    png_path, meta_path = _cache_paths(raster_id, max_size, mtime_ns)

    with _LOCK:
        if png_path.is_file() and meta_path.is_file():
            return png_path.read_bytes(), json.loads(meta_path.read_text(encoding="utf-8"))

        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        lut = _build_lut(spec["legend"])

        with rasterio.open(path) as ds:
            out_tr, out_w, out_h, bounds_wgs84, leaflet_bounds = _compute_warp_geometry(ds, max_size)
            src_nodata = ds.nodata
            nodata_val = 255 if src_nodata is None else src_nodata
            dst = np.full((out_h, out_w), nodata_val, dtype=np.uint8)
            reproject(
                source=rasterio.band(ds, 1),
                destination=dst,
                src_transform=ds.transform,
                src_crs=ds.crs,
                src_nodata=src_nodata,
                dst_transform=out_tr,
                dst_crs="EPSG:3857",
                dst_nodata=nodata_val,
                resampling=Resampling.nearest,
            )

        rgba = lut[dst]
        if src_nodata is not None:
            nd_int = int(src_nodata)
            if 0 <= nd_int <= 255:
                rgba[dst == nd_int, 3] = 0

        img = Image.fromarray(rgba, mode="RGBA")
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True, compress_level=6)
        png_bytes = buf.getvalue()

        overlay_meta = {
            "id": raster_id,
            "width": out_w,
            "height": out_h,
            "bounds_wgs84": bounds_wgs84,
            "leaflet_bounds": leaflet_bounds,
            "display_crs": "EPSG:3857",
            "max_size": max_size,
        }

        # Write cache files atomically-ish (remove stale variants of same raster_id)
        for old in CACHE_DIR.glob(f"{raster_id}_*"):
            try:
                old.unlink()
            except OSError:
                pass
        png_path.write_bytes(png_bytes)
        meta_path.write_text(json.dumps(overlay_meta), encoding="utf-8")

        return png_bytes, overlay_meta
