"""Centralized, environment-configurable paths anchored to the backend/ directory.

Avoids hardcoded Windows paths and prevents CWD-dependent path bugs when uvicorn
is launched from either the repository root (`--app-dir backend`) or `backend/`.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _resolve_dir(env_name: str, default: Path) -> Path:
    raw = os.getenv(env_name, "").strip()
    if not raw:
        return default
    p = Path(raw)
    return p if p.is_absolute() else (BACKEND_DIR / p).resolve()


DATA_DIR = _resolve_dir("DATA_DIR", BACKEND_DIR / "data")
LAYER_DIR = DATA_DIR / "layers"
META_FILE = DATA_DIR / "meta.json"

# Jammu District U-Net & real GEE GIS output directories (matching backend/ layout)
MODEL_DIR = _resolve_dir("MODEL_DIR", BACKEND_DIR / "model")
RASTERS_DIR = _resolve_dir("RASTERS_DIR", BACKEND_DIR / "rasters")
STATS_DIR = _resolve_dir("STATS_DIR", BACKEND_DIR / "statistics")
REPORTS_DIR = _resolve_dir("REPORTS_DIR", BACKEND_DIR / "reports")

# Ensure writable vector layer folder exists; GIS output dirs are read-only sources.
LAYER_DIR.mkdir(parents=True, exist_ok=True)
