// All backend calls live here. Change VITE_API_URL in .env if the backend is elsewhere.
export const BASE = import.meta.env.VITE_API_URL || "http://localhost:8000/api";

async function request(path, options) {
  let res;
  try {
    res = await fetch(BASE + path, options);
  } catch {
    throw new Error(`Cannot reach the backend at ${BASE}. Is it running?`);
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body.detail) {
        msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      /* response had no JSON body */
    }
    throw new Error(msg);
  }
  return res.json();
}

const form = (fields) => {
  const f = new FormData();
  Object.entries(fields).forEach(([k, v]) => f.append(k, v));
  return f;
};

export const getLayers = () => request("/layers");
export const getLayer = (name) => request(`/layers/${name}`);
export const getStats = () => request("/stats");

// Module 1: Urban planning (JDA) and road connectivity (PWD)
export const extractBuildings = (image) =>
  request("/buildings/extract", { method: "POST", body: form({ image }) });
export const extractRoads = (image) =>
  request("/roads/extract", { method: "POST", body: form({ image }) });
export const uploadLayer = (name, file) =>
  request(`/layers/upload/${name}`, { method: "POST", body: form({ file }) });

// Module 2: connectivity analysis
export const analyseConnectivity = (maxDist) =>
  request("/connectivity", { method: "POST", body: form({ max_dist: maxDist }) });

// Module 3: sustainable development (NDVI)
export const analyseVegetation = (before, after, red, nir) =>
  request("/vegetation/change", {
    method: "POST",
    body: form({ before, after, red, nir }),
  });

// Resolve backend-relative asset URLs (e.g. /api/gis/rasters/.../overlay.png)
export const assetUrl = (path) => {
  if (!path) return "";
  if (/^https?:\/\//i.test(path)) return path;
  const origin = BASE.replace(/\/api\/?$/, "");
  return `${origin}${path.startsWith("/") ? "" : "/"}${path}`;
};

// Jammu District real GIS raster metadata & overlays
export const getGisRasters = (maxSize = 1400) =>
  request(`/gis/rasters?max_size=${encodeURIComponent(maxSize)}`);
export const getRasterMeta = (rasterId, maxSize = 1400) =>
  request(`/gis/rasters/${encodeURIComponent(rasterId)}/meta?max_size=${encodeURIComponent(maxSize)}`);

// Stage 4: Jammu District real GIS analytics & downloads
export const getGisOverview = () => request("/gis/overview");
export const getLandCoverStats = () => request("/gis/stats/land-cover");
export const getChangeDetectionStats = () => request("/gis/stats/change-detection");
export const getBuiltUpStats = () => request("/gis/stats/built-up");
export const getVegetationStats = () => request("/gis/stats/vegetation");
export const getProjectSummary = () => request("/gis/stats/summary");
export const getSpatialSummary = (window = "all") =>
  request(`/gis/stats/spatial-summary?window=${encodeURIComponent(window)}`);
export const getGisFiles = () => request("/gis/files");
export const getTopology = () => request("/topology");

// Stage 5: Live U-Net inference (4-band Sentinel-2 B2, B3, B4, B8)
export const getModelStatus = (preload = false) =>
  request(`/model/status${preload ? "?preload=true" : ""}`);
export const getModelInfo = () => request("/model/info");
export const uploadModelImage = (image, bands = "1,2,3,4") =>
  request("/model/upload", {
    method: "POST",
    body: form({ image, bands }),
  });
export const predictLandCover = ({ image, uploadId, bands = "1,2,3,4", maxOverlaySize = 1200, jobId } = {}) => {
  const fields = { bands, max_overlay_size: maxOverlaySize };
  if (image) fields.image = image;
  if (uploadId) fields.upload_id = uploadId;
  if (jobId) fields.job_id = jobId;
  return request("/model/predict", {
    method: "POST",
    body: form(fields),
  });
};
export const getModelJob = (jobId) =>
  request(`/model/jobs/${encodeURIComponent(jobId)}`);
export const getPredictions = (limit = 20) =>
  request(`/model/predictions?limit=${encodeURIComponent(limit)}`);
export const getPrediction = (predId) =>
  request(`/model/predictions/${encodeURIComponent(predId)}`);
export const getPredictionStats = (predId) =>
  request(`/model/predictions/${encodeURIComponent(predId)}/statistics`);
