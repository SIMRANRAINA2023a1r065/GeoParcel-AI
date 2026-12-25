# PROJECT REPORT — Automated Urban Planning Intelligence from GIS Data (GeoParcel AI)

## 1. Problem Statement
Rapid urban expansion in Jammu District alters land-cover patterns, reduces agricultural and vegetated areas, and challenges road connectivity and infrastructure planning. Manual GIS inspection of large satellite scenes is slow and hard to operationalize for stakeholders. This project combines GIS spatial analysis, Google Earth Engine (GEE) derived multi-temporal datasets, and a trained PyTorch U-Net deep learning model in a single interactive web platform.

## 2. Objectives
1. Provide an interactive web GIS platform to visualize Jammu District rasters, vector layers, and change-detection outputs.
2. Quantify 9-class land cover, 2024–2025 land-cover transitions, built-up expansion, vegetation gain/loss, and NDVI dynamics using verified projected (`EPSG:32643`) datasets.
3. Integrate the actual trained ResNet34 U-Net checkpoint for live tiled inference on uploaded 4-band Sentinel-2 GeoTIFF imagery while preserving CRS and georeferencing.
4. Expose structured REST APIs, analytics dashboards, printable HTML reports, and downloadable CSV/PNG/DOCX deliverables without altering original source datasets.

## 3. Study Area
- **Region:** Jammu District, Jammu and Kashmir, India
- **Coordinate Reference System (metric analysis):** `EPSG:32643` (UTM Zone 43N, 10 m × 10 m pixels = 100 m²/pixel)
- **Display CRS (web map):** `EPSG:3857` (Web Mercator) with `EPSG:4326` Leaflet bounds
- **Raster Dimensions:** `7992 × 6508` pixels
- **Geographic Envelope (`EPSG:4326`):** West `74.311532`, South `32.47428`, East `75.167628`, North `33.06317`

## 4. Data Sources
All verified statistics and rasters are sourced from the project's actual files:
- **Sentinel-2 Imagery:** 4-band GeoTIFF composites (`B2` Blue, `B3` Green, `B4` Red, `B8` NIR) for 2024 and 2025 (`10 m` resolution).
- **Dynamic World Land-Cover Labels:** 9-class thematic rasters (`0` Water, `1` Trees, `2` Grass, `3` Flooded Vegetation, `4` Crops, `5` Shrub & Scrub, `6` Built-up Area / Settlements, `7` Bare Ground, `8` Snow & Ice).
- **Boundary & Vector Data:** `Jammu_District_Boundary.geojson`, `Jammu_Google_Open_Buildings.geojson` (380 MB in `backend/data/layers/`), plus derived `vegetation_loss.geojson`, `vegetation_gain.geojson`, and `buildings_classical.geojson`.
- **Precomputed GEE Statistics & Visuals:** 7 CSV files in `backend/statistics/`, 10 PNG figures and `Jammu_Urban_Intelligence_Final_Report.docx` in `backend/reports/`.

## 5. Methodology & GIS Processing Workflow
1. **Raster Warping & Caching (`raster_service.py`):** Source `EPSG:32643` GeoTIFFs are reprojected to `EPSG:3857` using **nearest-neighbor resampling** so discrete class IDs are never blended. Rendered RGBA PNGs are cached under `backend/data/.overlay_cache/` keyed by raster ID, size, and file `mtime_ns`.
2. **Vector Spatial Analysis (`main.py`, `report.py`, `topology.py`):** Geometries are projected to `EPSG:32643` for metric area/length calculations, union-based deduplication, nearest-road accessibility via Shapely `STRtree`, settlement clustering, and topology validation.
3. **Change Detection & Transition Matrix (`gis_data.py`):** Pixel counts from 2024 and 2025 Dynamic World rasters are converted at `0.0001 km²/pixel` (`100 m²/pixel`) to quantify net change, persistent built-up, expansion sources, and top-10 class transitions.

## 6. NDVI Methodology
- Computed from Red (`B4`) and NIR (`B8`) bands as:
  $$\text{NDVI} = \frac{\text{NIR} - \text{Red}}{\text{NIR} + \text{Red}}$$
- Live two-date analysis (`POST /api/vegetation/change`) aligns both rasters to the same grid, masks invalid/nodata pixels, identifies vegetation (`NDVI > 0.3`), and flags loss (`ΔNDVI < -0.15`) and gain (`ΔNDVI > 0.15`), exporting separate vector layers (`vegetation_loss`, `vegetation_gain`).
- The precomputed 2024–2025 NDVI change visual (`Jammu_NDVI_Change_Map_2024_2025.png`) is displayed honestly as a **non-GeoTIFF source figure** rather than stretched onto estimated map coordinates.

## 7. U-Net Architecture & Implementation
Documented verbatim from `backend/model/U-Net_Training.ipynb` and verified against the actual checkpoint `Jammu_U-Net_Best_Model.pth`:
- **Model:** `segmentation_models_pytorch.Unet(encoder_name="resnet34", encoder_weights=None, in_channels=4, classes=9, activation=None)`
- **Parameters:** `24,440,665` (`278` state-dict tensors)
- **Checkpoint:** Epoch `37`, `val_loss = 0.3738`, `val_iou = 0.5852` (`58.52%`), size `293,586,577` bytes
- **Training Setup:** `354` valid `256×256` tiles (`247` train / `53` val / `54` test), random flips + 90° rotations, `AdamW(lr=0.0003, weight_decay=0.0001)`, `CosineAnnealingLR(T_max=40)`, `CrossEntropyLoss` with balanced class weights and `ignore_index=255`, `batch_size=8`, `40` epochs.
- **Preprocessing:** Per-band 2nd–98th percentile min-max stretch over valid finite non-nodata pixels, clipped to `[0, 1]`; invalid pixels set to `0.0`.
- **Tiled Inference (`unet_service.py`):** Non-overlapping `256×256` tiles with zero-padding on edge tiles, cropped back to original dimensions, nodata masked to `255`, written as LZW-compressed single-band `uint8` GeoTIFF preserving original CRS, transform, and dimensions.
- **Important Task Distinction:** This is a **multiclass land-cover segmentation model**. Class `6` quantifies pixel-level **Built-up Area / Settlements** area (`m²`, `ha`, `km²`), not discrete building polygon counts.

## 8. System Architecture
```text
React + Vite + Leaflet Frontend (port 5173)
        │  REST / FormData / PNG Overlays (CORS-restricted)
        ▼
FastAPI Backend (port 8000)
  ├── /api/layers, /api/stats, /api/connectivity, /api/vegetation/change, /api/topology, /api/report
  ├── /api/gis/*   ──► gis_data.py (CSVs, reports) & raster_service.py (EPSG:3857 cache)
  └── /api/model/* ──► unet_service.py (PyTorch ResNet34 U-Net singleton, tiled inference)
        │
        ▼
File Storage: backend/model/ | backend/rasters/ | backend/statistics/ | backend/reports/ | backend/data/
(Optional PostGIS via DATABASE_URL)
```

## 9. Verified Results
### 9.1 Offline U-Net Test Evaluation (from `U-Net_Training.ipynb`, Cells 25 & 27)
- **Test Loss:** `0.3659`
- **Test mIoU:** `56.03%`
- **Class-wise Test IoU:** Water `75.80%`, Trees `86.84%`, Grass `21.94%`, Flooded Vegetation `0.00%`, Crops `85.48%`, Shrub & Scrub `47.65%`, Built-up Area / Settlements `79.61%`, Bare Ground `63.65%`, Snow & Ice `0.00%`.

### 9.2 Verified Live Full-District U-Net Prediction (`93271db42c09`)
Run on real `Jammu_Sentinel2_RGB_2024.tif` (`7992×6508`, `EPSG:32643`, 10 m, `832` tiles, `84.51 s` on CPU):
- **Total valid predicted area:** `24,119,436` pixels = `2,411,943,600.0 m²` = `241,194.36 ha` = `2,411.9436 km²`
- **Predicted class breakdown:**
  - Water (`0`): `570,676` px (`5,706.76 ha`, `2.37%`)
  - Trees (`1`): `8,528,490` px (`85,284.90 ha`, `35.36%`)
  - Grass (`2`): `323,084` px (`3,230.84 ha`, `1.34%`)
  - Flooded Vegetation (`3`): `0` px (`0.00%`)
  - Crops (`4`): `7,427,656` px (`74,276.56 ha`, `30.80%`)
  - Shrub & Scrub (`5`): `1,815,248` px (`18,152.48 ha`, `7.53%`)
  - Built-up Area / Settlements (`6`): `4,980,152` px (`49,801.52 ha`, `20.65%`)
  - Bare Ground (`7`): `474,130` px (`4,741.30 ha`, `1.97%`)
  - Snow & Ice (`8`): `0` px (`0.00%`)

### 9.3 Verified 2024–2025 GIS & NDVI Statistics (from `backend/statistics/`)
- **District-Clipped Land Cover (`Jammu_Final_Clipped_Area_Statistics.csv`):** Trees `859.19 km²` (`35.66%`), Crops `732.264 km²` (`30.39%`), Built-up `520.404 km²` (`21.60%`), Shrub & Scrub `148.026 km²` (`6.14%`), Bare Ground `63.43 km²` (`2.63%`), Water `59.905 km²` (`2.49%`), Grass `26.506 km²` (`1.10%`).
- **Built-up Expansion (2024 → 2025):** `523.736 km²` → `528.577 km²` (net **`+4.841 km²`**).
- **Vegetation Change (2024 → 2025):** Gain `40.762 km²`, Loss `37.183 km²`, Net **`+3.579 km²`**, Persistent Vegetation `979.975 km²`.
- **NDVI Change (2024 → 2025):** Increase `559.712 km²` (`23.21%`), Decrease `347.282 km²` (`14.40%`), Stable `1,504.950 km²` (`62.40%`); Mean NDVI `0.4942` → `0.5039`.

## 10. Limitations
- Rare classes (**Flooded Vegetation**, **Snow & Ice**) have very few training pixels (`945` and `139` pixels respectively) and achieve `0.00%` test IoU.
- No ground-truth accuracy metrics are fabricated for new uploaded scenes; live inference outputs are evaluated visually and statistically unless labeled ground truth is supplied.
- Model performs pixel-level multiclass land-cover classification, not individual building footprint polygonization or counting.
- Verified `buildings.geojson` / `roads.geojson` layers are not currently seeded into `backend/data/layers/` (though `Jammu_Google_Open_Buildings.geojson` and `Jammu_District_Boundary.geojson` exist there under their original names).
- CPU inference for a full-district `7992×6508` scene takes ~85 seconds (CUDA accelerates inference when available).

## 11. Future Scope
- Seed processed Jammu building and road network GeoJSON layers into PostGIS for full district-scale connectivity analytics.
- Train/fine-tune with overlapping sliding windows and additional seasonal Sentinel-2 scenes to improve minority classes (`Grass`, `Flooded Vegetation`, `Shrub & Scrub`).
- Add optional polygonization of class `6` (`Built-up Area / Settlements`) or a dedicated building-instance model for discrete building counts.
- Export direct PDF reports server-side and add user authentication for multi-user deployment.

## 12. Conclusion
GeoParcel AI delivers a verified, reproducible, and protected Urban Planning GIS platform for Jammu District, unifying real multi-temporal Sentinel-2/Dynamic World analytics with live PyTorch ResNet34 U-Net inference, interactive Leaflet visualization, and comprehensive reporting.
