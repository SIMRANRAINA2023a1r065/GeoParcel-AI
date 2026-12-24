import { useEffect, useState } from "react";
import * as api from "../api";

export default function ModelPanel({
  busy,
  onRunPrediction,
  livePrediction,
  livePredVisible,
  onToggleLivePred,
  livePredOpacity,
  onLivePredOpacity,
  onZoomToPrediction,
}) {
  const [status, setStatus] = useState(null);
  const [statusErr, setStatusErr] = useState("");
  const [file, setFile] = useState(null);
  const [bands, setBands] = useState("1,2,3,4");

  useEffect(() => {
    api
      .getModelStatus(false)
      .then(setStatus)
      .catch((e) => setStatusErr(e.message || "Could not reach model status API."));
  }, []);

  const off = !!busy;
  const ckptOk = !!status?.checkpoint?.exists;
  const testMiou = status?.evaluation?.test_miou_pct;
  const epoch = status?.checkpoint_metadata?.epoch;
  const valLoss = status?.checkpoint_metadata?.val_loss;

  const handlePredict = () => {
    if (!file || off) return;
    onRunPrediction(file, bands, (res) => {
      setStatus((prev) => (prev ? { ...prev, loaded: true, device: res.device } : prev));
    });
  };

  return (
    <section className="panel">
      <h2>U-Net Live Inference (9-Class)</h2>
      {statusErr && <p className="hint warn-text">{statusErr}</p>}
      {status && (
        <div className="model-meta">
          <div className="model-badges">
            <span className={`dash-badge ${ckptOk ? "ok" : "warn"}`}>
              {status.loaded ? `Loaded (${status.device.toUpperCase()})` : ckptOk ? "Checkpoint Ready" : "Missing"}
            </span>
            <span className="dash-badge">ResNet34 U-Net</span>
            {testMiou !== undefined && <span className="dash-badge">mIoU {testMiou}%</span>}
          </div>
          <div className="model-spec">
            Patch: <b>256×256</b> · Bands: <b>B2, B3, B4, B8</b>
            {epoch ? <> · Epoch <b>{epoch}</b></> : null}
            {valLoss !== undefined && valLoss !== null ? <> · Val Loss <b>{valLoss}</b></> : null}
          </div>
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
          accept=".tif,.tiff"
          hidden
          disabled={off}
          onChange={(e) => setFile(e.target.files[0] || null)}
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
          onChange={(e) => setBands(e.target.value)}
          placeholder="1,2,3,4"
        />
      </div>

      <button
        className="btn primary"
        disabled={!file || !ckptOk || off}
        onClick={handlePredict}
      >
        Run U-Net Prediction
      </button>
      <p className="hint">
        Saves separately under <code>predictions/</code>. Never modifies verified rasters or layers.
      </p>

      {livePrediction && (
        <div className="live-pred-box">
          <div className="live-pred-head">
            <strong>Live Prediction Ready</strong>
            <span className="hint" style={{ margin: 0 }}>
              {livePrediction.inference_seconds}s · {livePrediction.width}×{livePrediction.height} px
            </span>
          </div>
          <label className="layer-row">
            <input
              type="checkbox"
              checked={!!livePredVisible}
              onChange={onToggleLivePred}
            />
            <span>Show live prediction overlay</span>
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
            <a
              className="dash-link-btn"
              href={api.assetUrl(livePrediction.raster_url)}
              download={`Jammu_UNet_Prediction_${livePrediction.prediction_id}.tif`}
            >
              Download GeoTIFF
            </a>
          </div>
          <div className="live-pred-classes">
            {livePrediction.classes
              .filter((c) => c.pixels > 0)
              .sort((a, b) => b.percentage - a.percentage)
              .slice(0, 5)
              .map((c) => (
                <div key={c.class_id} className="live-pred-cls">
                  <span><span className="dot" style={{ background: c.color, marginRight: 6 }} />{c.name}</span>
                  <b>{c.percentage}%</b>
                </div>
              ))}
          </div>
        </div>
      )}
    </section>
  );
}
