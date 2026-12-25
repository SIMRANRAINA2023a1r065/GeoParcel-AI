# GeoParcel AI — Urban Planning GIS & U-Net Intelligence (Jammu District)

An end-to-end Urban Planning GIS and deep-learning web application for **Jammu District, Jammu & Kashmir, India**. It integrates verified Google Earth Engine (Sentinel-2 & Dynamic World) outputs, interactive Leaflet mapping, land-cover change detection, NDVI/vegetation analysis, analytics reporting, and live tiled **ResNet34 U-Net** inference.

---

## Features

- **Interactive GIS Map (React + Leaflet)**
  - Initialized to verified Jammu District bounds (`EPSG:4326`: `[[32.475815, 74.312608], [33.062711, 75.167021]]`) with working **Zoom to Jammu District** control.
  - 5 georeferenced GeoTIFF raster overlays warped to `EPSG:3857` (nearest-neighbor resampling) with ON/OFF toggles, opacity sliders, disk cache, and dynamic legends.
  - Honest non-GeoTIFF source figure viewer for the Matplotlib NDVI Change map (`Jammu_NDVI_Change_Map_2024_2025.png`).
  - Vector layer overlays (`buildings`, `roads`, `buildings_connectivity`, `settlements`, `vegetation_loss`, `vegetation_gain`, `buildings_classical`, `roads_classical`, `change_new`, `change_lost`) with popups.
- **Stage 4 GIS Analytics Dashboard & Reports**
  - Project summary KPIs, 9-class Dynamic World land-cover statistics (full & district-clipped), 2024–2025 change detection, top-10 transitions, transition matrix (`km²` / pixels), built-up expansion sources, vegetation & NDVI change analysis, spatial summary & topology snapshot, and downloadable CSVs, PNG figures, printable HTML report (`/api/report?window=all`), and Word final report (`Jammu_Urban_Intelligence_Final_Report.docx`).
- **Stage 5 Live U-Net Deep Learning Integration**
  - Loads the trained PyTorch checkpoint `backend/model/Jammu_U-Net_Best_Model.pth` (`segmentation_models_pytorch.Unet`, `resnet34` encoder, 4 input bands `B2/B3/B4/B8` → 9 classes, `strict=True`, zero random-weights fallback).
  - Supports CPU and CUDA inference with singleton model caching (`threading.Lock`).
  - Validates uploaded GeoTIFFs (`POST /api/model/upload`), runs non-overlapping `256×256` tiled inference with edge zero-padding, preserves CRS/transform/dimensions, exports LZW-compressed `uint8` GeoTIFF (`nodata=255`) + `EPSG:3857` RGBA PNG overlay, tracks live tile-by-tile progress (`GET /api/model/jobs/{job_id}`), and computes class-wise pixel, `m²`, `ha`, `km²`, and `%` statistics.
  - Live prediction history and dashboard tab clearly separated from verified GIS statistics.
- **Data Protection**
  - Original verified vector layers, source rasters, CSVs, reports, and model checkpoints are never overwritten.
  - Classical RGB extractions write only to `buildings_classical` / `roads_classical`.
  - Live uploads and predictions are stored separately under `backend/data/uploads/` and `backend/data/predictions/<id>/`.
  - `DELETE /api/layers` preserves verified layers by default (`include_verified=false`).

---

## Technology Stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, python-dotenv, python-multipart |
| Geospatial | Rasterio, PyProj, Shapely, SciPy, scikit-image, Pillow, NumPy |
| Deep Learning | PyTorch (`2.16.0+cpu` in verified `.venv`), `segmentation-models-pytorch` (`0.6.0`), ResNet34 U-Net |
| Frontend | React 18, Vite 5, Leaflet, React-Leaflet |
| Storage | File-based GeoJSON/JSON/GeoTIFF (optional PostgreSQL/PostGIS via `DATABASE_URL`) |

---

## Project Structure

```text
GeoParcel-AI/
├── README.md
├── PROJECT_REPORT.md
├── TESTING_REPORT.md
├── package.json
├── backend/
│   ├── requirements.txt
│   ├── .env.example
│   ├── seed_layers.py / seed_change.py / check_roads.py
│   ├── app/
│   │   ├── main.py              # FastAPI app, classical CV, connectivity, NDVI, layers, stats
│   │   ├── settings.py          # Environment-configurable paths anchored to backend/
│   │   ├── gis_data.py          # Verified CSV stats, summaries, visuals, download listing
│   │   ├── raster_service.py    # EPSG:32643 -> EPSG:3857 nearest-neighbor PNG overlay cache
│   │   ├── unet_service.py      # Trained ResNet34 U-Net loading, validation, tiled inference
│   │   ├── report.py            # Printable HTML spatial summary report (/api/report)
│   │   ├── topology.py          # Vector topology validation (/api/topology)
│   │   ├── db.py                # Optional PostGIS adapter
│   │   └── routers/
│   │       ├── gis.py           # /api/gis/* routes
│   │       └── model.py         # /api/model/* routes
│   ├── model/
│   │   ├── Jammu_U-Net_Best_Model.pth   # Trained checkpoint (gitignored, 280 MB)
│   │   └── U-Net_Training.ipynb         # Original training notebook
│   ├── rasters/                 # 5 display GeoTIFF overlays (gitignored)
│   ├── statistics/              # 7 verified CSV statistic tables
│   ├── reports/                 # 10 PNG figures + final DOCX report + CSV
│   └── data/                    # Runtime storage (gitignored)
│       ├── layers/              # Vector GeoJSON layers
│       ├── rasters/             # Source GEE GeoTIFFs (Sentinel-2, NDVI, LC, Built-up)
│       ├── uploads/             # Staged GeoTIFF uploads (/api/model/upload)
│       ├── predictions/         # Live U-Net prediction outputs
│       ├── .overlay_cache/      # Cached EPSG:3857 PNG overlays
│       └── meta.json            # Analysis metadata (e.g. NDVI summary)
└── frontend/
    ├── package.json
    ├── vite.config.js
    ├── .env.example
    └── src/
        ├── main.jsx
        ├── App.jsx
        ├── api.js
        ├── layerStyles.js
        ├── styles.css
        └── components/
            ├── Sidebar.jsx
            ├── RasterControls.jsx
            ├── ModelPanel.jsx
            ├── MapView.jsx
            ├── Legend.jsx
            ├── StatsPanel.jsx
            └── AnalyticsDashboard.jsx
```

---

## Installation & Startup Instructions

### 1. Backend (FastAPI + PyTorch)

```powershell
cd "Z:\Minor Project\GeoParcel-AI\backend"
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
# Optional: copy .env.example to .env to customize paths/CORS/DATABASE_URL
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- API root: `http://127.0.0.1:8000`
- Interactive Swagger docs: `http://127.0.0.1:8000/docs`

### 2. Frontend (React + Vite)

```powershell
cd "Z:\Minor Project\GeoParcel-AI\frontend"
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

- Web application: `http://127.0.0.1:5173`
- Production build: `npm run build` (output in `frontend/dist/`)

---

## Dataset & Model Checkpoint Requirements

Place these gitignored files in the corresponding directories before full demonstration:

- **Trained model checkpoint (`backend/model/`):**
  - `Jammu_U-Net_Best_Model.pth` (PyTorch dict with `epoch`, `model_state_dict`, `optimizer_state_dict`, `val_loss`, `val_iou`, `class_weights`; trained for 4-band Sentinel-2 `B2, B3, B4, B8` → 9 Dynamic World classes)
- **Display GeoTIFF rasters (`backend/rasters/`):**
  - `Jammu_District_Clipped_LandCover.tif`
  - `Jammu_U-Net_LandCover_Prediction.tif`
  - `Jammu_LandCover_Change_Map.tif`
  - `Jammu_BuiltUp_Expansion_2024_2025.tif`
  - `Jammu_Vegetation_Change_2024_2025.tif`
- **Source imagery for live inference (e.g., `backend/data/rasters/`):**
  - Any georeferenced 4-band Sentinel-2 GeoTIFF (`B2, B3, B4, B8`), such as `Jammu_Sentinel2_RGB_2024.tif` or `Jammu_Sentinel2_RGB_2025.tif`.
- **Optional PostGIS:** Set `DATABASE_URL` in `backend/.env` to store vector layers in PostgreSQL/PostGIS instead of JSON files.

---

## API Overview

### Core GIS, Vector & Analysis Endpoints
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Service health & storage mode (`file` or `postgis`) |
| `GET` | `/api/layers` | List supported vector layer names |
| `GET` | `/api/layers/{name}` | Return GeoJSON FeatureCollection for a layer |
| `POST` | `/api/layers/upload/{name}` | Upload GeoJSON (`buildings_classical` / `roads_classical`; verified layers protected) |
| `POST` | `/api/buildings/extract` | Classical RGB building extraction → `buildings_classical` |
| `POST` | `/api/roads/extract` | Classical RGB road extraction → `roads_classical` |
| `POST` | `/api/connectivity` | Building-to-road nearest distance & settlement clustering |
| `POST` | `/api/vegetation/change` | Two-date GeoTIFF NDVI change analysis |
| `GET` | `/api/stats` | Vector & analysis summary metrics |
| `GET` | `/api/topology` | Geometry validity, overlaps & road component checks |
| `GET` | `/api/report?window=all` | Printable HTML spatial summary report |

### Jammu GIS Raster, Statistics & File Endpoints (`/api/gis`)
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/gis/overview` | Study area, CRS, model summary & asset availability |
| `GET` | `/api/gis/rasters?max_size=1400` | Metadata for all 5 GeoTIFF rasters + NDVI source figure |
| `GET` | `/api/gis/rasters/{id}/meta` | Single raster metadata & WGS84 bounds |
| `GET` | `/api/gis/rasters/{id}/overlay.png` | Cached `EPSG:3857` RGBA PNG overlay |
| `GET` | `/api/gis/stats/land-cover` | Full & clipped 9-class area statistics |
| `GET` | `/api/gis/stats/change-detection` | 2024–2025 class changes & transition matrix |
| `GET` | `/api/gis/stats/built-up` | Built-up expansion & conversion breakdown |
| `GET` | `/api/gis/stats/vegetation` | Vegetation gain/loss & NDVI categories |
| `GET` | `/api/gis/stats/summary` | Final project summary CSV metrics |
| `GET` | `/api/gis/stats/spatial-summary` | JSON mirror of `/api/report` data |
| `GET` | `/api/gis/files` | List downloadable visuals, CSVs & DOCX report |
| `GET` | `/api/gis/visuals/{filename}` | Serve PNG visual from `backend/reports/` |
| `GET` | `/api/gis/reports/{filename}` | Download DOCX/PDF/PNG/CSV from `backend/reports/` |
| `GET` | `/api/gis/statistics/{filename}` | Download CSV from `backend/statistics/` |

### Live U-Net Inference Endpoints (`/api/model`)
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/model/status` | Checkpoint availability, ML dependencies, device & metrics (`?preload=true`) |
| `GET` | `/api/model/info` | Full architecture, normalization, training config & class schema |
| `POST` | `/api/model/upload` | Validate & stage a 4-band GeoTIFF under `backend/data/uploads/` |
| `POST` | `/api/model/predict` | Run tiled `256×256` U-Net inference on `image` file or `upload_id` |
| `GET` | `/api/model/jobs/{job_id}` | Poll live inference progress & tile counts |
| `GET` | `/api/model/predictions` | List saved live prediction runs (newest first) |
| `GET` | `/api/model/predictions/{id}` | Full prediction metadata JSON |
| `GET` | `/api/model/predictions/{id}/statistics` | Class-wise pixels, `m²`, `ha`, `km²`, and `%` |
| `GET` | `/api/model/predictions/{id}/overlay.png` | `EPSG:3857` RGBA PNG overlay |
| `GET` | `/api/model/predictions/{id}/raster` | Download georeferenced LZW GeoTIFF (alias: `/raster.tif`) |

---

## Troubleshooting

- **Backend won't reach from browser / CORS error:** Confirm `CORS_ORIGINS` in `backend/.env` matches your frontend URL (`http://localhost:5173,http://127.0.0.1:5173`).
- **Raster shows `Missing`:** Ensure the exact `.tif` filenames exist in `backend/rasters/`.
- **Model shows `Checkpoint Missing`:** Place `Jammu_U-Net_Best_Model.pth` in `backend/model/`.
- **Slow live inference on large Sentinel-2 scenes:** On CPU, a full `7992×6508` scene (`832` tiles) takes ~85 seconds. A CUDA-capable GPU is used automatically when available.
- **Large upload rejected:** Default `MAX_UPLOAD_MB` is `1024` (configurable via environment variable).
