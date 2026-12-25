import { useEffect, useState } from "react";
import * as api from "../api";

const fmtBytes = (bytes) => {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

const fmtNum = (v, digits = 2) => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return Number(v).toLocaleString(undefined, { maximumFractionDigits: digits });
};

export default function ModelPanel({
  busy,
  onRunPrediction,
  predProgress = null,
  predictions = [],
  livePrediction,
  livePredVisible,
  onToggleLivePred,
  livePredOpacity,
  onLivePredOpacity,
  onZoomToPrediction,
  onSelectPrediction,
  onOpenPredictionStats,
}) {
  const [info, setInfo] = useState(null);
  const [statusErr, setStatusErr] = useState("");
  const [file, setFile] = useState(null);
  const [stagedUpload, setStagedUpload] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState("");
  const [bands, setBands] = useState("1,2,3,4");
  const [showDetails, setShowDetails] = useState(false);

  const loadInfo = () => {
    setStatusErr("");
    api
      .getModelInfo()
      .then(setInfo)
      .catch(() => {
        // Fallback to /model/status if older backend is running
        api
          .getModelStatus(false)
          .then(setInfo)
          .catch((e) => setStatusErr(e.message || "Could not reach model status API."));
      });
  };

  useEffect(() => {
    loadInfo();
  }, []);

  const off = !!busy || uploading;
  const ckptOk = !!info?.checkpoint?.exists;
  const depsOk = info?.dependencies ? !!info.dependencies.ml_ready : true;
  const modelReady = !!info?.loaded || (ckptOk && depsOk && !info?.load_error);
  const testMiou = info?.evaluation?.test_miou_pct;
  const epoch = info?.checkpoint_metadata?.epoch ?? info?.training_config?.best_epoch;
  const valLoss = info?.checkpoint_metadata?.val_loss ?? info?.training_config?.best_val_loss;
  const arch = info?.architecture;

  const handleFileChange = (e) => {
    const picked = e.target.files[0] || null;
    setFile(picked);
    setStagedUpload(null);
    setUploadErr("");
  };

  const handleValidateUpload = async () => {
    if (!file || off) return;
    setUploading(true);
    setUploadErr("");
    setStagedUpload(null);
    try {
      const meta = await api.uploadModelImage(file, bands);
      setStagedUpload(meta);
    } catch (e) {
      setUploadErr(e.message || "Uploaded GeoTIFF failed validation.");
    } finally {
      setUploading(false);
    }
  };

  const handlePredict = () => {
    if ((!file && !stagedUpload?.upload_id) || off || !modelReady) return;
    setUploadErr("");
    onRunPrediction({
      file: stagedUpload?.upload_id ? null : file,
      uploadId: stagedUpload?.upload_id || null,
      bands,
      onDone: (res) => {
        setInfo((prev) => (prev ? { ...prev, loaded: true, ready: true, device: res.device } : prev));
      },
      onError: (msg) => setUploadErr(msg),
    });
  };

  const nonZeroClasses = (livePrediction?.classes || [])
    .filter((c) => c.pixels > 0)
    .sort((a, b) => b.percentage - a.percentage);

  return (
    <section className="panel">
      <h2>U-Net Live Inference (9-Class)</h2>
      {statusErr && <p className="hint warn-text">{statusErr}</p>}

      {info && (
        <div className="model-meta">
          <div className="model-badges">
            <span className={`dash-badge ${info.loaded ? "ok" : modelReady ? "ok" : "warn"}`}>
              {info.loaded
                ? `Loaded (${(info.device || "cpu").toUpperCase()})`
                : modelReady
                ? `Ready (${(info.device || "cpu").toUpperCase()})`
                : !ckptOk
                ? "Checkpoint Missing"
                : !depsOk
                ? "ML Deps Missing"
                : "Unavailable"}
            </span>
            <span className="dash-badge">
              {arch?.encoder_name ? `${arch.encoder_name} ${arch.model}` : "ResNet34 U-Net"}
            </span>
            {testMiou !== undefined && (
              <span className="dash-badge" title="Offline test mIoU recorded in U-Net_Training.ipynb">
                NB mIoU {testMiou}%
              </span>
            )}
          </div>
          <div className="model-spec">
            Input: <b>{arch?.in_channels ?? 4} bands</b> (B2, B3, B4, B8) · Output: <b>{arch?.classes ?? 9} classes</b> · Tile: <b>{arch?.tile_size ?? 256}×{arch?.tile_size ?? 256}</b>
            {epoch ? <> · Epoch <b>{epoch}</b></> : null}
            {valLoss !== undefined && valLoss !== null ? <> · Val Loss <b>{valLoss}</b></> : null}
          </div>
          {!ckptOk && (
            <div className="model-alert warn">
              Checkpoint <code>{info.checkpoint?.filename || "Jammu_U-Net_Best_Model.pth"}</code> is not present in{" "}
              <code>backend/model/</code>. Inference is disabled until the trained weights are added.
            </div>
          )}
          {ckptOk && !depsOk && (
            <div className="model-alert warn">
              PyTorch / segmentation-models-pytorch not installed in the backend environment. Install{" "}
              <code>backend/requirements.txt</code> to enable real inference.
            </div>
          )}
          {info.load_error && ckptOk && depsOk && (
            <div className="model-alert warn">Load error: {info.load_error}</div>
          )}
          <button
            type="button"
            className="model-details-toggle"
            onClick={() => setShowDetails((s) => !s)}
          >
            {showDetails ? "Hide" : "Show"} architecture &amp; checkpoint details
          </button>
          {showDetails && (
            <div className="model-details-box">
              <div><b>Library:</b> {arch?.library || "segmentation_models_pytorch"}</div>
              <div><b>Checkpoint:</b> {info.checkpoint?.filename} ({ckptOk ? fmtBytes(info.checkpoint.size_bytes) : "missing"})</div>
              <div><b>Normalization:</b> {info.preprocessing?.normalization}</div>
              <div><b>Task scope:</b> Multiclass land-cover segmentation. Class 6 reports pixel-level <i>Built-up Area / Settlements</i> area (m², ha, km²), not discrete building polygon counts.</div>
              <button type="button" className="dash-link-btn" style={{ marginTop: 6 }} onClick={loadInfo}>
                Recheck Status
              </button>
            </div>
          )}
        </div>
      )}

      <div className="field">
        <span className="field-label">Sentinel-2 GeoTIFF (4 bands: B2, B3, B4, B8)</span>
        <label className={`file-pick ${off ? "disabled" : ""}`} htmlFor="unet-img">
          <span className="file-btn">Choose file</span>
          <span className="file-name">{file ? file.name : "No file selected"}</span>
        </label>
        <input
          id="unet-img"
          type="file"
          accept=".tif,.tiff,.geotiff"
          hidden
          disabled={off}
          onChange={handleFileChange}
        />
      </div>

      <div className="field">
        <label className="field-label" htmlFor="unet-bands">Band order (1-based: B2, B3, B4, B8)</label>
        <input
          id="unet-bands"
          className="input"
          type="text"
          value={bands}
          disabled={off}
          onChange={(e) => {
            setBands(e.target.value);
            setStagedUpload(null);
          }}
          placeholder="1,2,3,4"
        />
      </div>

      <div className="model-btn-row">
        <button
          type="button"
          className="btn"
          disabled={!file || off}
          onClick={handleValidateUpload}
        >
          {uploading ? "Validating…" : "Validate Upload"}
        </button>
        <button
          type="button"
          className="btn primary"
          disabled={(!file && !stagedUpload?.upload_id) || !modelReady || off}
          onClick={handlePredict}
        >
          Run U-Net
        </button>
      </div>

      {uploadErr && <div className="model-alert error">{uploadErr}</div>}

      {stagedUpload && (
        <div className="model-upload-ok">
          <strong>Validated GeoTIFF</strong>
          <div>{stagedUpload.original_filename}</div>
          <div className="hint" style={{ margin: "2px 0 0" }}>
            {stagedUpload.width}×{stagedUpload.height} px · {stagedUpload.band_count} band(s) · {stagedUpload.crs} ·{" "}
            {stagedUpload.tile_grid?.total_tiles ?? "—"} tile(s)
          </div>
        </div>
      )}

      {predProgress && predProgress.status !== "completed" && predProgress.status !== "failed" && (
        <div className="model-progress">
          <div className="model-progress-head">
            <span>{predProgress.message || "Running inference…"}</span>
            <b>{Math.round(predProgress.progress_pct || 0)}%</b>
          </div>
          <div className="model-progress-track">
            <div
              className="model-progress-fill"
              style={{ width: `${Math.min(100, Math.max(2, predProgress.progress_pct || 0))}%` }}
            />
          </div>
          {predProgress.tiles_total > 0 && (
            <div className="hint" style={{ margin: "3px 0 0" }}>
              Tiles: {predProgress.tiles_done || 0} / {predProgress.tiles_total}
            </div>
          )}
        </div>
      )}

      <p className="hint">
        Saves separately under <code>backend/data/predictions/</code>. Never modifies verified rasters or layers.
      </p>

      {livePrediction && (
        <div className="live-pred-box">
          <div className="live-pred-head">
            <strong>Active Prediction</strong>
            <span className="hint" style={{ margin: 0 }}>
              {livePrediction.inference_seconds}s · {livePrediction.width}×{livePrediction.height} px
            </span>
          </div>
          <div className="hint" style={{ margin: "0 0 4px" }}>
            {livePrediction.input_filename} · {livePrediction.crs} · {(livePrediction.device || "cpu").toUpperCase()}
          </div>
          <label className="layer-row">
            <input
              type="checkbox"
              checked={!!livePredVisible}
              onChange={onToggleLivePred}
            />
            <span>Show prediction overlay on map</span>
          </label>
          {livePredVisible && (
            <div className="opacity-row">
              <span className="opacity-label">Opacity</span>
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={livePredOpacity}
                onChange={(e) => onLivePredOpacity(parseFloat(e.target.value))}
                className="raster-slider"
              />
              <span className="opacity-pct">{Math.round(livePredOpacity * 100)}%</span>
            </div>
          )}
          <div className="live-pred-actions">
            <button type="button" className="dash-link-btn" onClick={onZoomToPrediction}>
              Zoom to Prediction
            </button>
            {onOpenPredictionStats && (
              <button type="button" className="dash-link-btn" onClick={onOpenPredictionStats}>
                Analytics
              </button>
            )}
            <a
              className="dash-link-btn"
              href={api.assetUrl(livePrediction.raster_url)}
              download={`Jammu_UNet_Prediction_${livePrediction.prediction_id}.tif`}
            >
              GeoTIFF
            </a>
          </div>
          <div className="live-pred-classes">
            {nonZeroClasses.slice(0, 6).map((c) => (
              <div key={c.class_id} className="live-pred-cls">
                <span>
                  <span className="dot" style={{ background: c.color, marginRight: 6 }} />
                  {c.name}
                </span>
                <b>
                  {c.percentage}% ({fmtNum(c.area_ha, 1)} ha)
                </b>
              </div>
            ))}
          </div>
        </div>
      )}

      {predictions.length > 0 && (
        <div className="model-history">
          <div className="model-history-title">Prediction History ({predictions.length})</div>
          <div className="model-history-list">
            {predictions.map((p) => {
              const active = livePrediction?.prediction_id === p.prediction_id;
              return (
                <button
                  key={p.prediction_id}
                  type="button"
                  className={`model-history-item ${active ? "active" : ""}`}
                  onClick={() => onSelectPrediction && onSelectPrediction(p)}
                >
                  <span className="dash-truncate"><b>{p.input_filename || p.prediction_id}</b></span>
                  <span className="model-history-meta">
                    {p.width}×{p.height} · {p.inference_seconds}s
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
