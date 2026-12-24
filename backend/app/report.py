"""Automated spatial summary report (HTML, print-friendly).

All vector statistics are calculated in EPSG:32643 from the active storage backend
(PostGIS if DATABASE_URL is configured, otherwise settings.LAYER_DIR).
Overlapping building polygons are deduplicated via unary_union so built-up area is
never double-counted while leaving source geometries untouched.
Model evaluation metrics are read dynamically from the real project summary CSV.
"""
import json
import math
from datetime import date
from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
import numpy as np
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform as shp_transform, unary_union
from shapely.strtree import STRtree

from . import db, gis_data, settings
from .topology import topology_checks

router = APIRouter()
_to_utm = Transformer.from_crs(4326, 32643, always_xy=True).transform


def _load(name):
    if db.db_enabled():
        return db.load_layer_db(name).get("features", [])
    p = settings.LAYER_DIR / f"{name}.geojson"
    if not p.is_file():
        return []
    return json.loads(p.read_text(encoding="utf-8")).get("features", [])


def _geom_utm(f):
    g_raw = f.get("geometry")
    if not g_raw:
        return None
    try:
        g = shp_transform(_to_utm, shape(g_raw))
        if g.is_empty:
            return None
        bounds = np.asarray(g.bounds, dtype=float)
        if not np.isfinite(bounds).all():
            return None
        return g
    except Exception:
        return None


def _valid_utm_geoms(features):
    """Return list of (feature, utm_geom) for non-empty valid projected geometries."""
    out = []
    invalid = 0
    for f in features:
        g = _geom_utm(f)
        if g is None:
            invalid += 1
            continue
        if not g.is_valid:
            invalid += 1
            continue
        out.append((f, g))
    return out, invalid


def _truthy(v):
    return v is True or v == 1 or str(v).lower() in ("1", "true")


def _source_label(feat, default="unspecified"):
    raw = (feat.get("properties") or {}).get("source")
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip()


def _format_source_key(src):
    low = src.lower()
    if low == "osm":
        return "OpenStreetMap (osm)"
    if low == "predicted":
        return "Predicted (U-Net / road extraction)"
    return src


def compute_report_data(window: str = "all") -> dict:
    """Compute all verified spatial summary report metrics (used by API & tests)."""
    buildings = _load("buildings")
    roads = _load("roads")
    conn = _load("buildings_connectivity")
    sett = _load("settlements")
    new = _load("change_new")
    lost = _load("change_lost")
    if window != "all":
        new = [f for f in new if (f.get("properties") or {}).get("window") == window]
        lost = [f for f in lost if (f.get("properties") or {}).get("window") == window]

    warnings: list[str] = []

    # ---- Buildings (EPSG:32643, union area avoids double-counting overlaps) ----
    b_valid, b_invalid = _valid_utm_geoms(buildings)
    b_geoms = [g for _, g in b_valid]
    b_raw_area = sum(float(g.area) for g in b_geoms if math.isfinite(g.area))
    b_union_area = float(unary_union(b_geoms).area) if b_geoms else 0.0
    b_overlap_m2 = max(0.0, b_raw_area - b_union_area)

    b_sources: dict[str, int] = {}
    for f, _ in b_valid:
        s = _source_label(f)
        b_sources[s] = b_sources.get(s, 0) + 1

    if not b_geoms:
        warnings.append("No valid building geometries are loaded.")

    # ---- Roads (EPSG:32643, breakdown by source) ----
    r_valid, r_invalid = _valid_utm_geoms(roads)
    r_geoms = [g for _, g in r_valid]
    road_km = sum(float(g.length) for g in r_geoms if math.isfinite(g.length)) / 1000.0

    r_by_source: dict[str, dict] = {}
    for f, g in r_valid:
        s = _source_label(f)
        rec = r_by_source.setdefault(s, {"count": 0, "length_km": 0.0})
        rec["count"] += 1
        rec["length_km"] += float(g.length) / 1000.0
    for rec in r_by_source.values():
        rec["length_km"] = round(rec["length_km"], 2)

    if not r_geoms:
        warnings.append("Roads layer is missing or empty. Road statistics and accessibility analysis require valid road geometries (OSM and/or predicted).")

    # ---- Accessibility (prefer saved connectivity layer if matching buildings; else compute live) ----
    access_source = "unavailable"
    dists: list[float] = []
    if conn and len(conn) == len(buildings):
        for f in conn:
            d = (f.get("properties") or {}).get("dist_to_road")
            if d is not None and math.isfinite(float(d)):
                dists.append(float(d))
        if dists:
            access_source = "connectivity_layer"
    elif conn and len(conn) != len(buildings):
        warnings.append(
            f"Saved buildings_connectivity layer ({len(conn):,} features) does not match current buildings layer ({len(buildings):,} features); re-run connectivity analysis to update saved settlements."
        )

    if not dists and b_geoms and r_geoms:
        cents = [g.centroid for g in b_geoms]
        _, live_d = STRtree(r_geoms).query_nearest(cents, return_distance=True, all_matches=False)
        dists = [float(x) for x in live_d if math.isfinite(float(x))]
        access_source = "computed_live"
        warnings.append("Saved buildings_connectivity layer was absent; accessibility distances were computed live from current building and road geometries (EPSG:32643).")
    elif not dists:
        warnings.append("Accessibility analysis unavailable because valid buildings and/or roads layers are missing.")

    n_acc = len(dists)
    w50 = sum(1 for d in dists if d <= 50.0) if n_acc else None
    w100 = sum(1 for d in dists if d <= 100.0) if n_acc else None
    pct50 = round(100.0 * w50 / n_acc, 1) if n_acc else None
    pct100 = round(100.0 * w100 / n_acc, 1) if n_acc else None
    mean_dist = round(float(np.mean(dists)), 1) if n_acc else None

    if sett and access_source == "connectivity_layer":
        sett_total = len(sett)
        sett_poor = sum(1 for f in sett if _truthy((f.get("properties") or {}).get("poorly_connected")))
    elif access_source == "computed_live":
        sett_total = None
        sett_poor = None
        warnings.append("Settlements layer is out of date or has not been generated for the current buildings/roads; run connectivity analysis to update settlements.")
    else:
        sett_total = None
        sett_poor = None

    # ---- Change candidates ----
    new_valid, _ = _valid_utm_geoms(new)
    lost_valid, _ = _valid_utm_geoms(lost)
    new_m2 = sum(float(g.area) for _, g in new_valid)
    lost_m2 = sum(float(g.area) for _, g in lost_valid)

    # ---- Topology ----
    topo = None
    topo_err = ""
    try:
        topo = topology_checks()
    except Exception as e:
        topo_err = str(e)

    # ---- Model performance (actual CSV, never hardcoded 0.44) ----
    lc_stats = gis_data.get_land_cover_stats()
    model_metrics = lc_stats.get("model_metrics", {})
    test_miou_str = model_metrics.get("test_miou")

    return {
        "window": window,
        "storage": "postgis" if db.db_enabled() else "file",
        "warnings": warnings,
        "buildings": {
            "count": len(buildings),
            "valid_count": len(b_valid),
            "invalid_count": b_invalid,
            "union_area_m2": round(b_union_area, 1),
            "raw_area_m2": round(b_raw_area, 1),
            "overlap_removed_m2": round(b_overlap_m2, 1),
            "sources": b_sources,
        },
        "roads": {
            "count": len(roads),
            "valid_count": len(r_valid),
            "invalid_count": r_invalid,
            "total_length_km": round(road_km, 2),
            "by_source": r_by_source,
        },
        "accessibility": {
            "source": access_source,
            "buildings_analysed": n_acc if n_acc else None,
            "within_50m": w50,
            "within_50m_pct": pct50,
            "within_100m": w100,
            "within_100m_pct": pct100,
            "mean_dist_m": mean_dist,
            "settlements": sett_total,
            "poorly_connected_settlements": sett_poor,
        },
        "topology": topo,
        "topology_error": topo_err,
        "change": {
            "new_count": len(new),
            "new_area_m2": round(new_m2, 1),
            "lost_count": len(lost),
            "lost_area_m2": round(lost_m2, 1),
        },
        "model": {
            "architecture": model_metrics.get("architecture", "U-Net"),
            "source": model_metrics.get("backbone_source"),
            "num_classes": model_metrics.get("num_classes"),
            "test_miou": test_miou_str,
            "summary_file": gis_data.FILES_STATS["project_summary"],
        },
    }


@router.get("/api/report", response_class=HTMLResponse)
def report(window: str = "all"):
    d = compute_report_data(window=window)
    b = d["buildings"]
    r = d["roads"]
    acc = d["accessibility"]
    ch = d["change"]
    t = d["topology"]
    m = d["model"]

    def row(k, v):
        return f"<tr><td>{escape(k)}</td><td><b>{escape(str(v))}</b></td></tr>"

    warn_html = ""
    if d["warnings"]:
        items = "".join(f"<li>{escape(w)}</li>" for w in d["warnings"])
        warn_html = f'<div class="warn"><strong>Data warnings</strong><ul>{items}</ul></div>'

    # Buildings rows
    b_rows = (
        row("Buildings (total features)", f"{b['count']:,}")
        + row("Valid projected geometries", f"{b['valid_count']:,}")
        + row("Built-up area — deduplicated union (m²)", f"{b['union_area_m2']:,.1f}")
        + row("Raw summed polygon area (m²)", f"{b['raw_area_m2']:,.1f}")
        + row("Overlap area avoided (m²)", f"{b['overlap_removed_m2']:,.1f}")
    )
    for src, cnt in sorted(b["sources"].items()):
        b_rows += row(f"  Source: {src}", f"{cnt:,} buildings")

    # Roads rows
    r_rows = (
        row("Road segments (total)", f"{r['count']:,}")
        + row("Total length (km)", f"{r['total_length_km']:,.2f}")
    )
    if r["by_source"]:
        for src, info in sorted(r["by_source"].items()):
            r_rows += row(
                f"  Source: {_format_source_key(src)}",
                f"{info['count']:,} segments ({info['length_km']:,.2f} km)",
            )
    else:
        r_rows += row("Road source status", "No valid road features loaded")

    # Accessibility rows
    if acc["source"] == "unavailable":
        acc_rows = (
            row("Status", "Unavailable — requires valid buildings and roads layers")
            + row("Buildings analysed", "N/A")
            + row("Within 50 m of a road", "N/A")
            + row("Within 100 m of a road", "N/A")
            + row("Settlements", "N/A")
            + row("Poorly connected settlements", "N/A")
        )
    else:
        src_note = (
            "Saved connectivity layer (buildings_connectivity)"
            if acc["source"] == "connectivity_layer"
            else "Computed live from buildings & roads (EPSG:32643)"
        )
        sett_val = f"{acc['settlements']:,}" if acc["settlements"] is not None else "Not generated"
        poor_val = f"{acc['poorly_connected_settlements']:,}" if acc["poorly_connected_settlements"] is not None else "Not generated"
        acc_rows = (
            row("Calculation source", src_note)
            + row("Buildings analysed", f"{acc['buildings_analysed']:,}")
            + row("Within 50 m of a road", f"{acc['within_50m']:,} ({acc['within_50m_pct']:.1f}%)")
            + row("Within 100 m of a road", f"{acc['within_100m']:,} ({acc['within_100m_pct']:.1f}%)")
            + row("Mean distance to nearest road (m)", f"{acc['mean_dist_m']:,.1f}")
            + row("Settlements", sett_val)
            + row("Poorly connected settlements", poor_val)
        )

    # Topology rows
    if t:
        topo_rows = (
            row("Invalid building geometries", t["invalid_buildings"])
            + row("Invalid road geometries", t["invalid_roads"])
            + row("Building pairs overlapping by more than 1 m²", t["overlapping_building_pairs"])
            + row("Road network fragments (2 m snapping tolerance)", t["road_components"])
            + row("Largest connected road fragment (km)", f"{t['largest_road_component_km']:,.2f}")
        )
    else:
        topo_rows = row("Topology checks", "unavailable: " + d["topology_error"])

    # Model evaluation note
    if m["test_miou"]:
        model_note = (
            f"Evaluated {m['architecture']} land-cover model ({m['num_classes']} classes, "
            f"{m['source']}): Test mIoU = <b>{escape(str(m['test_miou']))}</b> "
            f"(source: <code>{escape(m['summary_file'])}</code>). "
            "Change-detection candidates are unverified and should be visually validated."
        )
        model_rows = (
            row("Model architecture", m["architecture"])
            + row("Land-cover classes", m["num_classes"])
            + row("Training dataset", m["source"] or "Dynamic World (Sentinel-2)")
            + row("Test mIoU (evaluated)", m["test_miou"])
        )
    else:
        model_note = (
            "Evaluated U-Net Test mIoU could not be read from "
            f"<code>{escape(m['summary_file'])}</code>."
        )
        model_rows = row("Test mIoU (evaluated)", "Unavailable — summary CSV missing")

    html = f"""<!doctype html><html><head><meta charset="utf-8">
<title>Spatial Summary Report</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:820px;margin:30px auto;padding:0 16px;color:#0f172a}}
h1{{font-size:24px;margin-bottom:2px}} h2{{font-size:16px;margin-top:26px;border-bottom:1px solid #cbd5e1;padding-bottom:4px}}
table{{border-collapse:collapse;width:100%}} td{{padding:6px 8px;border-bottom:1px solid #e2e8f0}}
td:last-child{{text-align:right}} .note{{background:#fef3c7;padding:10px 12px;border-radius:6px;font-size:13px}}
.warn{{background:#fee2e2;border:1px solid #fca5a5;color:#7f1d1d;padding:10px 12px;border-radius:6px;font-size:13px;margin:14px 0}}
.warn ul{{margin:6px 0 0 18px;padding:0}}
.small{{color:#475569;font-size:12px}}
code{{background:#f1f5f9;padding:1px 4px;border-radius:3px;font-size:12px}}
@media print{{body{{margin:0;max-width:none}} h2{{page-break-after:avoid}} table{{page-break-inside:avoid}}}}
</style></head><body>
<h1>Urban Planning Intelligence: Spatial Summary Report</h1>
<div class="small">Generated {date.today().isoformat()} | Study window: {escape(window)} | Storage: {escape(d['storage'])}</div>
{warn_html}

<h2>1. Study area and data sources</h2>
<p>Jammu District study windows, derived from satellite imagery and vector datasets.
Roads combine OpenStreetMap and predicted road segments where available.
All areas and lengths are calculated in metric coordinates (EPSG:32643).
Building footprint area uses polygon union to avoid double-counting overlapping geometries.</p>

<h2>2. Buildings</h2><table>{b_rows}</table>

<h2>3. Roads</h2><table>{r_rows}</table>

<h2>4. Accessibility</h2><table>{acc_rows}</table>

<h2>5. Topology validation</h2><table>{topo_rows}</table>

<h2>6. Change candidates (unverified)</h2><table>
{row("New-building candidates", f"{ch['new_count']:,} ({ch['new_area_m2']:,.1f} m²)")}
{row("Lost-building candidates", f"{ch['lost_count']:,} ({ch['lost_area_m2']:,.1f} m²)")}</table>
<p class="small">The window filter applies to change candidates only.</p>

<h2>7. Model evaluation &amp; limitations</h2>
<table>{model_rows}</table>
<div class="note" style="margin-top:10px">{model_note}</div>
</body></html>"""
    return HTMLResponse(html)
