export default function RasterControls({
  rasters,
  figures,
  rasterVisible,
  rasterOpacity,
  onToggleRaster,
  onOpacityChange,
  showNdviFigure,
  onToggleNdviFigure,
  onFitRasters,
  rasterError,
}) {
  const ndviFig = figures?.find((f) => f.id === "ndvi_change");
  const hasAnyAvailable = rasters.some((r) => r.available);

  return (
    <section className="panel">
      <h2>Jammu GIS Raster Layers</h2>
      {rasterError && <p className="hint warn-text">{rasterError}</p>}
      {!rasterError && rasters.length === 0 && (
        <p className="hint">Loading raster overlays…</p>
      )}

      {rasters.map((r) => {
        const active = !!rasterVisible[r.id];
        const op = rasterOpacity[r.id] ?? r.default_opacity ?? 0.8;
        const pct = Math.round(op * 100);
        return (
          <div key={r.id} className="raster-item">
            <label className={`layer-row ${!r.available ? "muted-row" : ""}`}>
              <input
                type="checkbox"
                checked={active}
                disabled={!r.available}
                onChange={() => onToggleRaster(r.id)}
              />
              <span className="raster-label">
                <span className="raster-title">{r.short_title || r.title}</span>
                {!r.available && <span className="raster-badge missing">Missing</span>}
                {r.available && r.crs && (
                  <span className="raster-sub">{r.crs} · {r.resolution?.[0] ?? 10} m</span>
                )}
              </span>
            </label>
            {active && r.available && (
              <div className="opacity-row">
                <span className="opacity-label">Opacity</span>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  value={op}
                  onChange={(e) => onOpacityChange(r.id, parseFloat(e.target.value))}
                  aria-label={`${r.title} opacity`}
                  className="raster-slider"
                />
                <span className="opacity-pct">{pct}%</span>
              </div>
            )}
          </div>
        );
      })}

      {ndviFig && (
        <div className="raster-item">
          <label className={`layer-row ${!ndviFig.available ? "muted-row" : ""}`}>
            <input
              type="checkbox"
              checked={!!showNdviFigure}
              disabled={!ndviFig.available}
              onChange={onToggleNdviFigure}
            />
            <span className="raster-label">
              <span className="raster-title">
                {ndviFig.short_title || ndviFig.title}
                <span className="raster-badge fig">Figure</span>
              </span>
              <span className="raster-sub">Source map figure (non-GeoTIFF)</span>
            </span>
          </label>
        </div>
      )}

      {rasters.length > 0 && !hasAnyAvailable && (
        <p className="hint warn-text">
          Source GeoTIFF files not found in <code>backend/rasters/</code>. No placeholder rasters are generated.
        </p>
      )}

      <button
        className="btn"
        onClick={onFitRasters}
      >
        Zoom to Jammu District
      </button>
    </section>
  );
}
