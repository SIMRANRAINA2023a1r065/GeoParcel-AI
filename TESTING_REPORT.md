# TESTING REPORT — Stage 6 Final Verification

All results below reflect actual automated tests executed on `2026-12-26` against `Z:\Minor Project\GeoParcel-AI` using `backend\.venv\Scripts\python.exe` (`torch 2.16.0+cpu`, `smp 0.6.0`, `rasterio 1.5.2`, `fastapi 0.168.5`) and `npm run build` (`vite 5.4.21`). No results are fabricated.

## Summary

| Category | Passed | Failed | Notes |
|---|---:|---:|---|
| Core API & Layer Endpoints | 15 | 0 | All 10 layer names, health, stats, topology |
| GIS Stats, Visuals & Reports | 11 | 0 | CSVs, HTML report, 7.8 MB DOCX report |
| Raster Metadata & PNG Overlays | 6 | 0 | All 5 GeoTIFFs (`EPSG:32643`) + cache PNGs |
| NDVI Source Figure Validation | 2 | 0 | Verified `kind: "figure"`, `georeferenced: false` |
| U-Net Model & Live Prediction | 9 | 0 | Real checkpoint load + real `93271db42c09` prediction |
| Security & Input Validation | 9 | 0 | Path traversal & invalid upload/predict rejections |
| **Total Automated Backend Tests** | **52** | **0** | **Exit code 0** |
| Frontend Production Build | 1 | 0 | `vite build` in `1.66s`, `0` errors |
| Automated Browser Console Check | — | — | `NOT TESTED` (Chrome remote debugging unavailable) |

---

## Detailed Backend Test Results

### Core API & Layers — `PASSED`
- `GET /api/health` → `200` (`{"status": "ok", "database": "file"}`, `31.6 ms`)
- `GET /` → `200` (`5.5 ms`)
- `GET /api/layers` → `200` (`10` layer names)
- `GET /api/layers/{name}` → `200` valid GeoJSON `FeatureCollection` for all 10 layers:
  - `vegetation_loss`: `284` features
  - `vegetation_gain`: `4` features
  - `buildings_classical`: `513` features
  - `buildings`, `roads`, `buildings_connectivity`, `settlements`, `change_new`, `change_lost`, `roads_classical`: `0` features (not currently seeded under those filenames)
- `GET /api/stats` → `200` (`13.0 ms`)
- `GET /api/topology` → `200` (`5.3 ms`)
- `GET /api/report?window=all` → `200` (`text/html`, `4,136 B`)

### GIS Statistics, Visuals & Reports — `PASSED`
- `GET /api/gis/overview` → `200` (`model_exists=True`, `docx_exists=True`)
- `GET /api/gis/stats/land-cover` → `200` (`3,223 B`)
- `GET /api/gis/stats/change-detection` → `200` (`4,511 B`)
- `GET /api/gis/stats/built-up` → `200` (`1,441 B`)
- `GET /api/gis/stats/vegetation` → `200` (`835 B`)
- `GET /api/gis/stats/summary` → `200` (`1,217 B`)
- `GET /api/gis/stats/spatial-summary?window=all` → `200` (`1,207 B`)
- `GET /api/gis/files` → `200` (`3,995 B`)
- `GET /api/gis/reports/Jammu_Urban_Intelligence_Final_Report.docx` → `200` (`7,846,174 B`)
- `GET /api/gis/statistics/Jammu_Final_Project_Summary.csv` → `200` (`text/csv`, `396 B`)

### Raster Validation (`backend/rasters/`) — `PASSED`
All 5 GeoTIFFs exist, share `CRS=EPSG:32643`, dimensions `7992×6508`, resolution `(10.0, 10.0) m`, `nodata=255.0`, and aligned WGS84 bounds `[[32.47428, 74.311532], [33.06317, 75.167628]]`:

| Raster ID | Filename | `/meta` | `/overlay.png` | PNG Size | Unique Values |
|---|---|---|---|---:|---|
| `land_cover_clipped` | `Jammu_District_Clipped_LandCover.tif` | `200` | `200` (`23.4 ms`) | `219,871 B` | `[0, 1, 2, 4, 5, 6, 7, 255]` |
| `land_cover_prediction` | `Jammu_U-Net_LandCover_Prediction.tif` | `200` | `200` (`20.7 ms`) | `220,695 B` | `[0, 1, 2, 4, 5, 6, 7, 255]` |
| `land_cover_change` | `Jammu_LandCover_Change_Map.tif` | `200` | `200` (`18.7 ms`) | `105,205 B` | `[0, 1, 255]` |
| `built_up_expansion` | `Jammu_BuiltUp_Expansion_2024_2025.tif` | `200` | `200` (`21.9 ms`) | `152,120 B` | `[0, 1, 2, 3, 255]` |
| `vegetation_change` | `Jammu_Vegetation_Change_2024_2025.tif` | `200` | `200` (`23.9 ms`) | `137,619 B` | `[0, 1, 2, 3, 255]` |

### NDVI Source Figure — `PASSED`
- `GET /api/gis/rasters/ndvi_change/meta` → `200` (`kind="figure"`, `georeferenced=False`, `available=True`)
- `GET /api/gis/visuals/Jammu_NDVI_Change_Map_2024_2025.png` → `200` (`image/png`, `6,013,987 B`)

### U-Net Model & Live Prediction — `PASSED`
- `GET /api/model/status?preload=true` → `200` (`loaded=True`, `device="cpu"`, `epoch=37`, `val_loss=0.3738`, `val_iou_pct=58.52`, `parameters=24440665`)
- `GET /api/model/info` → `200` (`task_type="multiclass_land_cover_segmentation"`, `encoder_name="resnet34"`)
- `GET /api/model/predictions` → `200` (`count=1`)
- `GET /api/model/predictions/93271db42c09` → `200` (input: `Jammu_Sentinel2_RGB_2024.tif`, `832` tiles, `84.51 s` CPU)
- `GET /api/model/predictions/93271db42c09/statistics` → `200` (`9` classes, `total_area_ha=241194.36`, `total_area_m2=2411943600.0`)
- `GET /api/model/predictions/93271db42c09/overlay.png` → `200` (`image/png`, `182,951 B`)
- `GET /api/model/predictions/93271db42c09/raster` → `200` (`image/tiff`, `1,505,651 B`)
- `prediction.tif` Rasterio integrity check → `PASSED` (`CRS=EPSG:32643`, `7992×6508`, `dtype=uint8`, `nodata=255.0`, `res=(10.0, 10.0)`, `vals=[0, 1, 2, 4, 5, 6, 7, 255]`)

### Security & Input Validation — `PASSED`
- Unknown layer `GET /api/layers/does_not_exist` → `404`
- Path traversal attempts on `/api/gis/reports/*`, `/api/gis/statistics/*`, `/api/gis/visuals/*`, `/api/model/predictions/*` → all blocked (`404`)
- `POST /api/model/upload` with `.txt` extension → `400`
- `POST /api/model/upload` with empty `.tif` → `400`
- `POST /api/model/predict` with 3 bands (`1,2,3`) → `400`
- `POST /api/model/predict` with neither `image` nor `upload_id` → `400`

---

## Frontend & Live Runtime Verification
- `npm run build` (`vite build`): **PASSED** (`83 modules transformed`, `dist/assets/index-CZWoapj5.css 32.46 kB`, `dist/assets/index-m9dMhNWn.js 375.12 kB`, `1.57s`, `0` errors).
- Live Uvicorn HTTP probe (`127.0.0.1:18001`): **PASSED** (`/api/health`, `/api/gis/overview`, `/api/model/status`, `/api/gis/rasters` returning `5/5` rasters available).
- Batched (`batch_size=8`) vs single-tile (`batch_size=1`) U-Net equivalence on a `300×300` crop of real `Jammu_Sentinel2_RGB_2024.tif`: **PASSED** (exact pixel-for-pixel match across all 4 tiles).
- `POST /api/buildings/extract` invalid extension rejection (`.txt`): **PASSED** (`400`).
- Automated Chrome DevTools console inspection & screenshots: **NOT TESTED** — Chrome remote debugging (`chrome://inspect/#remote-debugging` / `DevToolsActivePort`) was not enabled in this environment.

## Known Issues & Pending Items
1. **Verified vector layers (`buildings.geojson`, `roads.geojson`):** Not currently seeded into `backend/data/layers/`; those endpoints return empty `FeatureCollection`s (`0` features). `Jammu_Google_Open_Buildings.geojson` (380 MB) and `Jammu_District_Boundary.geojson` exist in `backend/data/layers/` untouched.
2. **Data Protection Note:** `backend/data/uploads/` currently holds two staged copies of `Jammu_Sentinel2_RGB_2024.tif` (~349 MB each) from earlier upload tests; no files were deleted during Stage 6 verification.
3. **Browser screenshots / console audit:** Manual visual check in your local browser at `http://127.0.0.1:5173` (or enabling Chrome remote debugging) is pending to capture final screenshots.
