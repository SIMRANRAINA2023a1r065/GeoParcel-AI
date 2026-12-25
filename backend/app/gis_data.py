"""Loaders for actual Jammu District GIS CSV statistics, transition matrix,
project summary, and generated report/visual files.

All numbers are read directly from the real files in settings.STATS_DIR and
settings.REPORTS_DIR -- nothing is fabricated or hardcoded.
"""

import csv
import math
from pathlib import Path
from typing import Any, Optional

from . import settings

# Dynamic World 9-class mapping matching the trained U-Net model
LAND_COVER_CLASSES = [
    {"id": 0, "name": "Water", "color": "#419BDF"},
    {"id": 1, "name": "Trees", "color": "#397D49"},
    {"id": 2, "name": "Grass", "color": "#88B053"},
    {"id": 3, "name": "Flooded Vegetation", "color": "#7A87C6"},
    {"id": 4, "name": "Crops", "color": "#E49635"},
    {"id": 5, "name": "Shrub & Scrub", "color": "#DFC35A"},
    {"id": 6, "name": "Built-up Area / Settlements", "color": "#C4281B"},
    {"id": 7, "name": "Bare Ground", "color": "#A59B8F"},
    {"id": 8, "name": "Snow & Ice", "color": "#B39FE1"},
]
CLASS_BY_ID = {c["id"]: c for c in LAND_COVER_CLASSES}
CLASS_BY_NAME = {c["name"]: c for c in LAND_COVER_CLASSES}

# Verified file names inside backend/statistics/
FILES_STATS = {
    "land_cover_full": "Jammu_LandCover_Area_Statistics.csv",
    "land_cover_clipped": "Jammu_Final_Clipped_Area_Statistics.csv",
    "land_cover_change": "Jammu_LandCover_Change_2024_2025.csv",
    "transition_matrix": "Jammu_LandCover_Transition_Matrix.csv",
    "vegetation_change": "Jammu_Vegetation_Change_Statistics.csv",
    "ndvi_change": "Jammu_NDVI_Change_Statistics.csv",
    "project_summary": "Jammu_Final_Project_Summary.csv",
}

# Verified file names inside backend/rasters/
FILES_RASTERS = {
    "land_cover_prediction": "Jammu_U-Net_LandCover_Prediction.tif",
    "land_cover_clipped": "Jammu_District_Clipped_LandCover.tif",
    "land_cover_change": "Jammu_LandCover_Change_Map.tif",
    "built_up_expansion": "Jammu_BuiltUp_Expansion_2024_2025.tif",
    "vegetation_change": "Jammu_Vegetation_Change_2024_2025.tif",
}

# Known project visuals & final report documents inside backend/reports/
FILES_VISUALS = {
    "land_cover_map": "Jammu_Final_LandCover_Map.png",
    "land_cover_pie": "Jammu_LandCover_PieChart.png",
    "land_cover_bar": "Jammu_LandCover_BarChart.png",
    "change_detection_map": "Jammu_LandCover_Change_Detection_2024_2025.png",
    "top10_transitions": "Jammu_Top10_LandCover_Transitions.png",
    "built_up_expansion_map": "Jammu_BuiltUp_Expansion_2024_2025.png",
    "vegetation_change_map": "Jammu_Vegetation_Change_2024_2025.png",
    "ndvi_change_map": "Jammu_NDVI_Change_Map_2024_2025.png",
    "ndvi_comparison_chart": "Jammu_Mean_NDVI_Comparison.png",
    "final_dashboard": "Jammu_Final_Analysis_Dashboard.png",
    "final_presentation_map": "Jammu_Final_Presentation_Map.png",
}

FINAL_DOCX_REPORT = "Jammu_Urban_Intelligence_Final_Report.docx"
MODEL_CHECKPOINT = "Jammu_U-Net_Best_Model.pth"

ALLOWED_VISUAL_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_REPORT_EXTS = {".docx", ".pdf", ".png", ".csv"}
ALLOWED_STATS_EXTS = {".csv"}

# 10 m x 10 m pixel = 100 m^2 = 0.0001 km^2
PIXEL_AREA_KM2 = 0.0001


def _parse_number(val: str) -> Any:
    s = (val or "").strip()
    if s == "":
        return None
    try:
        if "." in s or "e" in s.lower():
            f = float(s)
            return f if math.isfinite(f) else None
        return int(s)
    except ValueError:
        return s


def _read_csv_rows(filename: str) -> Optional[list[dict[str, Any]]]:
    path = settings.STATS_DIR / filename
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return [{k.strip(): _parse_number(v) for k, v in row.items() if k is not None} for row in reader]


def _extract_numeric_from_text(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else None
    if not isinstance(val, str):
        return None
    cleaned = val.replace("%", "").replace("km²", "").replace("km2", "").replace("+", "").strip()
    try:
        f = float(cleaned)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def safe_file_in_dir(directory: Path, filename: str, allowed_exts: set[str]) -> Optional[Path]:
    """Resolve `filename` strictly inside `directory` and check extension."""
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    base = directory.resolve()
    target = (base / filename).resolve()
    if target.parent != base:
        return None
    if target.suffix.lower() not in allowed_exts:
        return None
    if not target.is_file():
        return None
    return target


def get_overview() -> dict[str, Any]:
    rasters = {}
    for key, fname in FILES_RASTERS.items():
        p = settings.RASTERS_DIR / fname
        rasters[key] = {"filename": fname, "exists": p.is_file(), "size_bytes": p.stat().st_size if p.is_file() else 0}

    statistics = {}
    for key, fname in FILES_STATS.items():
        p = settings.STATS_DIR / fname
        statistics[key] = {"filename": fname, "exists": p.is_file(), "size_bytes": p.stat().st_size if p.is_file() else 0}

    visuals = {}
    for key, fname in FILES_VISUALS.items():
        p = settings.REPORTS_DIR / fname
        visuals[key] = {"filename": fname, "exists": p.is_file(), "size_bytes": p.stat().st_size if p.is_file() else 0}

    docx_path = settings.REPORTS_DIR / FINAL_DOCX_REPORT
    model_path = settings.MODEL_DIR / MODEL_CHECKPOINT

    return {
        "study_area": "Jammu District, Jammu and Kashmir, India",
        "crs": "EPSG:32643",
        "resolution_m": 10,
        "classes": LAND_COVER_CLASSES,
        "model": {
            "filename": MODEL_CHECKPOINT,
            "exists": model_path.is_file(),
            "size_bytes": model_path.stat().st_size if model_path.is_file() else 0,
            "architecture": "U-Net (ResNet34 encoder)",
            "in_channels": 4,
            "num_classes": len(LAND_COVER_CLASSES),
            "tile_size": 256,
            "task_type": "multiclass_land_cover_segmentation",
            "inference_ready": model_path.is_file(),
            "inference_note": (
                "ResNet34 U-Net (4-band Sentinel-2 B2/B3/B4/B8 → 9 Dynamic World classes, 256×256 tiled inference)."
                if model_path.is_file()
                else f"Checkpoint '{MODEL_CHECKPOINT}' not found in backend/model/. Inference requires the trained .pth file."
            ),
        },
        "final_report_docx": {
            "filename": FINAL_DOCX_REPORT,
            "exists": docx_path.is_file(),
            "size_bytes": docx_path.stat().st_size if docx_path.is_file() else 0,
        },
        "rasters": rasters,
        "statistics": statistics,
        "visuals": visuals,
    }


def _enrich_land_cover_rows(rows: Optional[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    if not rows:
        return []
    out = []
    for r in rows:
        cid = r.get("Class ID")
        cls_meta = CLASS_BY_ID.get(cid, {})
        out.append({
            "class_id": cid,
            "name": r.get("Land Cover"),
            "color": cls_meta.get("color", "#64748b"),
            "pixels": r.get("Pixels", 0),
            "area_ha": r.get("Area (Hectares)", 0.0),
            "area_km2": r.get("Area (km2)", 0.0),
            "percentage": r.get("Percentage (%)", 0.0),
        })
    return out


def get_project_summary() -> dict[str, Any]:
    rows = _read_csv_rows(FILES_STATS["project_summary"]) or []
    items = []
    by_param: dict[str, Any] = {}
    for r in rows:
        param = r.get("Parameter")
        val = r.get("Result")
        if param is not None:
            items.append({"parameter": str(param), "result": str(val) if val is not None else ""})
            by_param[str(param)] = val
    return {
        "source_file": FILES_STATS["project_summary"],
        "available": bool(rows),
        "items": items,
        "metrics": by_param,
    }


def get_land_cover_stats() -> dict[str, Any]:
    full = _enrich_land_cover_rows(_read_csv_rows(FILES_STATS["land_cover_full"]))
    clipped = _enrich_land_cover_rows(_read_csv_rows(FILES_STATS["land_cover_clipped"]))
    summary = get_project_summary()["metrics"]

    def _totals(items: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "total_pixels": sum(int(i["pixels"] or 0) for i in items),
            "total_area_ha": round(sum(float(i["area_ha"] or 0) for i in items), 2),
            "total_area_km2": round(sum(float(i["area_km2"] or 0) for i in items), 3),
        }

    return {
        "classes": LAND_COVER_CLASSES,
        "full": {
            "source_file": FILES_STATS["land_cover_full"],
            "available": bool(full),
            "rows": full,
            "totals": _totals(full) if full else None,
        },
        "clipped": {
            "source_file": FILES_STATS["land_cover_clipped"],
            "available": bool(clipped),
            "rows": clipped,
            "totals": _totals(clipped) if clipped else None,
        },
        "model_metrics": {
            "architecture": "U-Net",
            "backbone_source": "Google Earth Engine Dynamic World (Sentinel-2)",
            "num_classes": len(LAND_COVER_CLASSES),
            "test_miou": summary.get("U-Net Test mIoU"),
            "test_miou_pct": _extract_numeric_from_text(summary.get("U-Net Test mIoU")),
            "best_val_loss": None,
            "crs": "EPSG:32643",
            "resolution_m": 10,
        },
    }


def _read_transition_matrix() -> dict[str, Any]:
    path = settings.STATS_DIR / FILES_STATS["transition_matrix"]
    if not path.is_file():
        return {"source_file": FILES_STATS["transition_matrix"], "available": False, "labels": [], "matrix": [], "top_transitions": [], "totals": None}

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows or len(rows) < 2:
        return {"source_file": FILES_STATS["transition_matrix"], "available": False, "labels": [], "matrix": [], "top_transitions": [], "totals": None}

    labels = [c.strip() for c in rows[0][1:] if c.strip()]
    matrix: list[dict[str, Any]] = []
    transitions: list[dict[str, Any]] = []
    total_pixels = 0
    unchanged_pixels = 0

    for row in rows[1:]:
        if not row:
            continue
        from_label = row[0].strip()
        vals = [int(_parse_number(v) or 0) for v in row[1 : 1 + len(labels)]]
        matrix.append({"from_class": from_label, "counts": vals, "row_total_pixels": sum(vals)})
        for j, px in enumerate(vals):
            total_pixels += px
            to_label = labels[j]
            if from_label == to_label:
                unchanged_pixels += px
            elif px > 0:
                transitions.append({
                    "from_class": from_label,
                    "to_class": to_label,
                    "from_color": CLASS_BY_NAME.get(from_label, {}).get("color", "#64748b"),
                    "to_color": CLASS_BY_NAME.get(to_label, {}).get("color", "#64748b"),
                    "pixels": px,
                    "area_km2": round(px * PIXEL_AREA_KM2, 3),
                })

    transitions.sort(key=lambda t: t["pixels"], reverse=True)
    changed_pixels = total_pixels - unchanged_pixels
    return {
        "source_file": FILES_STATS["transition_matrix"],
        "available": True,
        "labels": labels,
        "matrix": matrix,
        "top_transitions": transitions[:10],
        "totals": {
            "total_pixels": total_pixels,
            "total_area_km2": round(total_pixels * PIXEL_AREA_KM2, 3),
            "unchanged_pixels": unchanged_pixels,
            "unchanged_area_km2": round(unchanged_pixels * PIXEL_AREA_KM2, 3),
            "changed_pixels": changed_pixels,
            "changed_area_km2": round(changed_pixels * PIXEL_AREA_KM2, 3),
            "changed_pct": round(100.0 * changed_pixels / total_pixels, 2) if total_pixels else 0.0,
        },
    }


def get_change_detection_stats() -> dict[str, Any]:
    raw_change = _read_csv_rows(FILES_STATS["land_cover_change"]) or []
    changes = []
    for r in raw_change:
        cid = r.get("Class ID")
        area_2024 = float(r.get("2024 Area (km2)") or 0.0)
        area_2025 = float(r.get("2025 Area (km2)") or 0.0)
        diff = float(r.get("Area Change (km2)") or 0.0)
        pct_change = round(100.0 * diff / area_2024, 2) if area_2024 > 0 else None
        changes.append({
            "class_id": cid,
            "name": r.get("Land Cover"),
            "color": CLASS_BY_ID.get(cid, {}).get("color", "#64748b"),
            "area_2024_km2": area_2024,
            "area_2025_km2": area_2025,
            "area_change_km2": diff,
            "pct_change": pct_change,
            "pixels_2024": r.get("2024 Pixels", 0),
            "pixels_2025": r.get("2025 Pixels", 0),
        })

    return {
        "period": "2024-2025",
        "source_file": FILES_STATS["land_cover_change"],
        "available": bool(changes),
        "class_changes": changes,
        "transition_matrix": _read_transition_matrix(),
    }


def get_built_up_stats() -> dict[str, Any]:
    change = get_change_detection_stats()
    bu_row = next((c for c in change["class_changes"] if c["class_id"] == 6), None)
    tm = change["transition_matrix"]

    persistent_px = 0
    expansion_px = 0
    loss_px = 0
    sources_of_expansion: list[dict[str, Any]] = []
    converted_to: list[dict[str, Any]] = []

    if tm["available"] and "Built-up Area / Settlements" in tm["labels"]:
        bu_name = "Built-up Area / Settlements"
        bu_idx = tm["labels"].index(bu_name)
        for row in tm["matrix"]:
            from_lbl = row["from_class"]
            counts = row["counts"]
            if from_lbl == bu_name:
                persistent_px = counts[bu_idx]
                for j, px in enumerate(counts):
                    if j != bu_idx and px > 0:
                        loss_px += px
                        converted_to.append({
                            "class": tm["labels"][j],
                            "color": CLASS_BY_NAME.get(tm["labels"][j], {}).get("color", "#64748b"),
                            "pixels": px,
                            "area_km2": round(px * PIXEL_AREA_KM2, 3),
                        })
            else:
                px = counts[bu_idx]
                if px > 0:
                    expansion_px += px
                    sources_of_expansion.append({
                        "class": from_lbl,
                        "color": CLASS_BY_NAME.get(from_lbl, {}).get("color", "#64748b"),
                        "pixels": px,
                        "area_km2": round(px * PIXEL_AREA_KM2, 3),
                    })
        sources_of_expansion.sort(key=lambda x: x["pixels"], reverse=True)
        converted_to.sort(key=lambda x: x["pixels"], reverse=True)

    summary = get_project_summary()["metrics"]
    return {
        "period": "2024-2025",
        "available": bu_row is not None,
        "built_up_2024_km2": bu_row["area_2024_km2"] if bu_row else _extract_numeric_from_text(summary.get("Built-up Area 2024")),
        "built_up_2025_km2": bu_row["area_2025_km2"] if bu_row else _extract_numeric_from_text(summary.get("Built-up Area 2025")),
        "net_change_km2": bu_row["area_change_km2"] if bu_row else _extract_numeric_from_text(summary.get("Net Built-up Increase")),
        "pct_change": bu_row["pct_change"] if bu_row else None,
        "persistent_built_up_pixels": persistent_px,
        "persistent_built_up_km2": round(persistent_px * PIXEL_AREA_KM2, 3),
        "new_built_up_pixels": expansion_px,
        "new_built_up_km2": round(expansion_px * PIXEL_AREA_KM2, 3),
        "lost_built_up_pixels": loss_px,
        "lost_built_up_km2": round(loss_px * PIXEL_AREA_KM2, 3),
        "expansion_sources": sources_of_expansion,
        "converted_to": converted_to,
        "source_files": [FILES_STATS["land_cover_change"], FILES_STATS["transition_matrix"]],
    }


def get_vegetation_stats() -> dict[str, Any]:
    veg_rows = _read_csv_rows(FILES_STATS["vegetation_change"]) or []
    ndvi_rows = _read_csv_rows(FILES_STATS["ndvi_change"]) or []
    summary = get_project_summary()["metrics"]

    veg_items = [
        {
            "metric": r.get("Metric"),
            "pixels": r.get("Pixels", 0),
            "area_km2": r.get("Area (km2)", 0.0),
        }
        for r in veg_rows
    ]
    ndvi_items = [
        {
            "category": r.get("Category"),
            "pixels": r.get("Pixels", 0),
            "area_km2": r.get("Area (km2)", 0.0),
            "percentage": r.get("Percentage (%)", 0.0),
        }
        for r in ndvi_rows
    ]

    gain = next((v["area_km2"] for v in veg_items if v["metric"] == "Vegetation Gain"), None)
    loss = next((v["area_km2"] for v in veg_items if v["metric"] == "Vegetation Loss"), None)
    net_change = round(float(gain) - float(loss), 3) if gain is not None and loss is not None else None

    mean_2024 = _extract_numeric_from_text(summary.get("Mean NDVI 2024"))
    mean_2025 = _extract_numeric_from_text(summary.get("Mean NDVI 2025"))
    mean_delta = round(mean_2025 - mean_2024, 4) if mean_2024 is not None and mean_2025 is not None else None

    return {
        "period": "2024-2025",
        "vegetation_change": {
            "source_file": FILES_STATS["vegetation_change"],
            "available": bool(veg_items),
            "rows": veg_items,
            "net_change_km2": net_change,
        },
        "ndvi_change": {
            "source_file": FILES_STATS["ndvi_change"],
            "available": bool(ndvi_items),
            "rows": ndvi_items,
            "mean_ndvi_2024": mean_2024,
            "mean_ndvi_2025": mean_2025,
            "mean_ndvi_delta": mean_delta,
        },
    }


def list_downloadable_files() -> dict[str, Any]:
    visuals = []
    for key, fname in FILES_VISUALS.items():
        p = settings.REPORTS_DIR / fname
        if p.is_file():
            visuals.append({
                "key": key,
                "filename": fname,
                "category": "visual",
                "size_bytes": p.stat().st_size,
                "url": f"/api/gis/visuals/{fname}",
                "download_url": f"/api/gis/reports/{fname}",
            })

    documents = []
    docx_p = settings.REPORTS_DIR / FINAL_DOCX_REPORT
    if docx_p.is_file():
        documents.append({
            "key": "final_report_docx",
            "filename": FINAL_DOCX_REPORT,
            "category": "document",
            "size_bytes": docx_p.stat().st_size,
            "download_url": f"/api/gis/reports/{FINAL_DOCX_REPORT}",
        })

    statistics = []
    for key, fname in FILES_STATS.items():
        p = settings.STATS_DIR / fname
        if p.is_file():
            statistics.append({
                "key": key,
                "filename": fname,
                "category": "csv",
                "size_bytes": p.stat().st_size,
                "download_url": f"/api/gis/statistics/{fname}",
            })

    return {
        "visuals": visuals,
        "documents": documents,
        "statistics": statistics,
        "missing_documents": [] if docx_p.is_file() else [FINAL_DOCX_REPORT],
    }
