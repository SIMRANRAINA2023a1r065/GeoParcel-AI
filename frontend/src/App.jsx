import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "./api";
import Sidebar from "./components/Sidebar";
import MapView from "./components/MapView";
import Legend from "./components/Legend";
import AnalyticsDashboard from "./components/AnalyticsDashboard";

function makeJobId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID().replace(/-/g, "").slice(0, 16);
  }
  return `job_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`;
}

export default function App() {
  const [layers, setLayers] = useState({}); // name -> GeoJSON
  const [visible, setVisible] = useState({}); // name -> boolean
  const [rasters, setRasters] = useState([]); // GeoTIFF overlay metadata
  const [figures, setFigures] = useState([]); // Non-georeferenced source figures (NDVI)
  const [rasterVisible, setRasterVisible] = useState({}); // id -> boolean
  const [rasterOpacity, setRasterOpacity] = useState({}); // id -> 0..1
  const [rasterError, setRasterError] = useState("");
  const [showNdviFigure, setShowNdviFigure] = useState(false);
  const [activeView, setActiveView] = useState("map"); // "map" | "dashboard"
  const [dashboardTab, setDashboardTab] = useState("overview");
  const [predictions, setPredictions] = useState([]);
  const [livePrediction, setLivePrediction] = useState(null);
  const [livePredVisible, setLivePredVisible] = useState(false);
  const [livePredOpacity, setLivePredOpacity] = useState(0.85);
  const [predProgress, setPredProgress] = useState(null);
  const [fitPredSignal, setFitPredSignal] = useState(0);
  const [stats, setStats] = useState({});
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState(null); // { type: "error" | "success", text }
  const [refreshId, setRefreshId] = useState(0);
  const [fitSignal, setFitSignal] = useState(0);
  const [fitRasterSignal, setFitRasterSignal] = useState(0);
  const hadData = useRef(false);
  const hadRasters = useRef(false);

  const notify = useCallback((type, text) => {
    setNotice({ type, text });
    if (type === "success") setTimeout(() => setNotice(null), 4000);
  }, []);

  // Reload every vector layer + statistics from the backend
  const refresh = useCallback(async () => {
    const names = await api.getLayers();
    const entries = await Promise.all(names.map(async (n) => [n, await api.getLayer(n)]));
    setLayers(Object.fromEntries(entries));
    setVisible((prev) => {
      const next = {};
      names.forEach((n) => (next[n] = prev[n] ?? true));
      // when the connectivity layer first appears, hide the plain buildings layer under it
      if (prev.buildings_connectivity === undefined && names.includes("buildings_connectivity")) {
        next.buildings = false;
      }
      return next;
    });
    setStats(await api.getStats());
    setRefreshId((id) => id + 1);
    if (!hadData.current && names.length > 0) {
      hadData.current = true;
      setFitSignal((s) => s + 1);
    }
  }, []);

  // Load real Jammu District GIS raster metadata once on startup
  const loadRasters = useCallback(async () => {
    try {
      setRasterError("");
      const data = await api.getGisRasters();
      const list = data.rasters || [];
      setRasters(list);
      setFigures(data.figures || []);
      setRasterVisible((prev) => {
        const next = { ...prev };
        list.forEach((r) => {
          if (next[r.id] === undefined) next[r.id] = !!r.default_visible && !!r.available;
        });
        return next;
      });
      setRasterOpacity((prev) => {
        const next = { ...prev };
        list.forEach((r) => {
          if (next[r.id] === undefined) next[r.id] = r.default_opacity ?? 0.8;
        });
        return next;
      });
      if (!hadRasters.current && list.some((r) => r.available)) {
        hadRasters.current = true;
        setFitRasterSignal((s) => s + 1);
      }
    } catch (e) {
      setRasterError(e.message || "Could not load Jammu GIS rasters.");
    }
  }, []);

  // Load historical live U-Net predictions (saved under backend/data/predictions/)
  const loadPredictions = useCallback(async () => {
    try {
      const data = await api.getPredictions(20);
      const list = data.predictions || [];
      setPredictions(list);
      setLivePrediction((prev) => prev || list[0] || null);
    } catch {
      /* backend may not have prediction history yet */
    }
  }, []);

  useEffect(() => {
    refresh().catch((e) => notify("error", e.message));
    loadRasters();
    loadPredictions();
  }, [refresh, loadRasters, loadPredictions, notify]);

  // Run a backend action, then reload layers and stats
  const run = useCallback(
    async (label, fn, successText) => {
      setBusy(label);
      setNotice(null);
      try {
        await fn();
        await refresh();
        if (successText) notify("success", successText);
      } catch (e) {
        notify("error", e.message);
      } finally {
        setBusy("");
      }
    },
    [refresh, notify]
  );

  const toggle = (name) => setVisible((v) => ({ ...v, [name]: !v[name] }));
  const toggleRaster = (id) => setRasterVisible((v) => ({ ...v, [id]: !v[id] }));
  const changeOpacity = (id, val) => setRasterOpacity((o) => ({ ...o, [id]: val }));
  const viewRasterOnMap = (rasterId) => {
    setRasterVisible((prev) => ({ ...prev, [rasterId]: true }));
    setActiveView("map");
    setFitRasterSignal((s) => s + 1);
  };
  const selectPrediction = useCallback((pred, zoom = false) => {
    setLivePrediction(pred);
    setLivePredVisible(true);
    if (zoom) {
      setActiveView("map");
      setFitPredSignal((s) => s + 1);
    }
  }, []);
  const runUnetPrediction = useCallback(
    async ({ file, uploadId, bands, onDone, onError }) => {
      const jobId = makeJobId();
      setBusy("Running U-Net inference (256×256 tiles)…");
      setNotice(null);
      setPredProgress({ job_id: jobId, status: "running", progress_pct: 5, message: "Uploading & validating GeoTIFF…" });

      const pollTimer = setInterval(async () => {
        try {
          const job = await api.getModelJob(jobId);
          setPredProgress(job);
          if (job.message) setBusy(job.message);
        } catch {
          /* job may not be registered yet during upload */
        }
      }, 450);

      try {
        const res = await api.predictLandCover({ image: file, uploadId, bands, jobId });
        clearInterval(pollTimer);
        setPredProgress({ job_id: jobId, status: "completed", progress_pct: 100, message: `Completed in ${res.inference_seconds}s.` });
        setLivePrediction(res);
        setLivePredVisible(true);
        setPredictions((prev) => [res, ...prev.filter((p) => p.prediction_id !== res.prediction_id)]);
        setActiveView("map");
        setFitPredSignal((s) => s + 1);
        if (onDone) onDone(res);
        notify("success", `U-Net prediction completed in ${res.inference_seconds}s.`);
      } catch (e) {
        clearInterval(pollTimer);
        setPredProgress({ job_id: jobId, status: "failed", progress_pct: 0, message: e.message });
        if (onError) onError(e.message);
        notify("error", e.message);
      } finally {
        setBusy("");
      }
    },
    [notify]
  );
  const ndviFig = figures.find((f) => f.id === "ndvi_change");

  return (
    <div className="app">
      <Sidebar
        layerNames={Object.keys(layers)}
        visible={visible}
        onToggle={toggle}
        rasters={rasters}
        figures={figures}
        rasterVisible={rasterVisible}
        rasterOpacity={rasterOpacity}
        onToggleRaster={toggleRaster}
        onOpacityChange={changeOpacity}
        showNdviFigure={showNdviFigure}
        onToggleNdviFigure={() => setShowNdviFigure((s) => !s)}
        onFitRasters={() => setFitRasterSignal((s) => s + 1)}
        rasterError={rasterError}
        stats={stats}
        busy={busy}
        run={run}
        onFit={() => setFitSignal((s) => s + 1)}
        activeView={activeView}
        onSelectView={(view) => {
          setActiveView(view);
          if (view === "dashboard") setDashboardTab("overview");
        }}
        onRunPrediction={runUnetPrediction}
        predProgress={predProgress}
        predictions={predictions}
        livePrediction={livePrediction}
        livePredVisible={livePredVisible}
        onToggleLivePred={() => setLivePredVisible((v) => !v)}
        livePredOpacity={livePredOpacity}
        onLivePredOpacity={setLivePredOpacity}
        onZoomToPrediction={() => {
          setActiveView("map");
          setFitPredSignal((s) => s + 1);
        }}
        onSelectPrediction={(p) => selectPrediction(p, true)}
        onOpenPredictionStats={() => {
          setDashboardTab("predictions");
          setActiveView("dashboard");
        }}
      />
      <main className="map-wrap">
        {activeView === "dashboard" ? (
          <AnalyticsDashboard
            onViewRasterOnMap={viewRasterOnMap}
            onBackToMap={() => setActiveView("map")}
            initialTab={dashboardTab}
            predictions={predictions}
            livePrediction={livePrediction}
            onSelectPrediction={(p) => selectPrediction(p, false)}
            onViewPredictionOnMap={(p) => selectPrediction(p, true)}
          />
        ) : (
          <>
            <MapView
              layers={layers}
              visible={visible}
              rasters={rasters}
              rasterVisible={rasterVisible}
              rasterOpacity={rasterOpacity}
              livePrediction={livePrediction}
              livePredVisible={livePredVisible}
              livePredOpacity={livePredOpacity}
              refreshId={refreshId}
              fitSignal={fitSignal}
              fitRasterSignal={fitRasterSignal}
              fitPredSignal={fitPredSignal}
            />
            <Legend
              rasters={rasters}
              figures={figures}
              rasterVisible={rasterVisible}
              showNdviFigure={showNdviFigure}
              livePrediction={livePrediction}
              livePredVisible={livePredVisible}
            />
            {showNdviFigure && ndviFig?.available && (
              <div className="ndvi-modal" role="dialog" aria-label="NDVI Change Map">
                <div className="ndvi-modal-head">
                  <div>
                    <strong>{ndviFig.title}</strong>
                    <div className="ndvi-modal-sub">
                      Actual source figure from GEE analysis (no GeoTIFF raster available for map projection)
                    </div>
                  </div>
                  <button
                    type="button"
                    className="ndvi-close"
                    onClick={() => setShowNdviFigure(false)}
                    aria-label="Close NDVI figure"
                  >
                    ×
                  </button>
                </div>
                <img
                  src={api.assetUrl(ndviFig.image_url)}
                  alt="Jammu NDVI Change Map 2024–2025"
                  className="ndvi-modal-img"
                />
              </div>
            )}
          </>
        )}
        {busy && (
          <div className="busy">
            <span className="spinner" /> {busy}
          </div>
        )}
        {notice && (
          <div className={`notice ${notice.type}`} role="alert">
            <span>{notice.text}</span>
            <button onClick={() => setNotice(null)} aria-label="Dismiss">
              ×
            </button>
          </div>
        )}
      </main>
    </div>
  );
}
