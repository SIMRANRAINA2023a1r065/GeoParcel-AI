import { useCallback, useEffect, useState } from "react";
import * as api from "../api";

const TABS = [
  { id: "overview", label: "Overview & Downloads" },
  { id: "landcover", label: "Land Cover" },
  { id: "change", label: "Change Detection" },
  { id: "builtup", label: "Built-up Expansion" },
  { id: "vegetation", label: "Vegetation & NDVI" },
  { id: "spatial", label: "Spatial Report & Topology" },
];

const fmtNum = (v, digits = 2) => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return Number(v).toLocaleString(undefined, { maximumFractionDigits: digits });
};

const fmtBytes = (bytes) => {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
};

const shortClass = (name) => {
  if (!name) return "";
  if (name === "Built-up Area / Settlements") return "Built-up";
  if (name === "Flooded Vegetation") return "Flooded Veg.";
  if (name === "Shrub & Scrub") return "Shrub/Scrub";
  return name;
};

function VisualCard({ visual, title, subtitle, onZoom }) {
  if (!visual) {
    return (
      <div className="dash-card dash-visual-missing">
        <div className="dash-card-title">{title}</div>
        <p className="hint">Not present in <code>backend/reports/</code> yet.</p>
      </div>
    );
  }
  const src = api.assetUrl(visual.url);
  return (
    <div className="dash-card dash-visual-card">
      <div className="dash-visual-head">
        <div>
          <div className="dash-card-title">{title}</div>
          {subtitle && <div className="hint" style={{ margin: 0 }}>{subtitle}</div>}
        </div>
        <a className="dash-link-btn" href={api.assetUrl(visual.download_url)} download={visual.filename}>
          PNG
        </a>
      </div>
      <button type="button" className="dash-img-btn" onClick={() => onZoom({ title, src, filename: visual.filename })}>
        <img src={src} alt={title} loading="lazy" className="dash-visual-img" />
      </button>
    </div>
  );
}

export default function AnalyticsDashboard({ onViewRasterOnMap, onBackToMap }) {
  const [tab, setTab] = useState("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lcScope, setLcScope] = useState("clipped");
  const [matrixUnit, setMatrixUnit] = useState("km2");
  const [lightbox, setLightbox] = useState(null);

  const [data, setData] = useState({
    overview: null,
    summary: null,
    landCover: null,
    change: null,
    builtUp: null,
    vegetation: null,
    spatial: null,
    files: null,
  });

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [overview, summary, landCover, change, builtUp, vegetation, spatial, files] =
        await Promise.all([
          api.getGisOverview(),
          api.getProjectSummary(),
          api.getLandCoverStats(),
          api.getChangeDetectionStats(),
          api.getBuiltUpStats(),
          api.getVegetationStats(),
          api.getSpatialSummary("all"),
          api.getGisFiles(),
        ]);
      setData({ overview, summary, landCover, change, builtUp, vegetation, spatial, files });
    } catch (e) {
      setError(e.message || "Failed to load GIS analytics data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const visualByKey = Object.fromEntries((data.files?.visuals || []).map((v) => [v.key, v]));

  const renderOverview = () => {
    const items = data.summary?.items || [];
    const mm = data.landCover?.model_metrics || {};
    const sp = data.spatial;
    const topo = sp?.topology;
    const missingDocs = data.files?.missing_documents || [];

    return (
      <div className="dash-section">
        <div className="dash-section-head">
          <div>
            <h3>Final Project Summary — Jammu District</h3>
            <p className="hint">
              Source: <code>{data.summary?.source_file || "Jammu_Final_Project_Summary.csv"}</code> · All values read directly from actual output files.
            </p>
          </div>
          <div className="dash-btn-row">
            <button type="button" className="dash-action-btn" onClick={() => onViewRasterOnMap("land_cover_clipped")}>
              Open Land Cover Map
            </button>
            <a className="dash-action-btn secondary" href={`${api.BASE}/report?window=all`} target="_blank" rel="noreferrer">
              Printable HTML Report
            </a>
          </div>
        </div>

        <div className="dash-kpi-grid">
          {items.map((it) => (
            <div className="dash-kpi" key={it.parameter}>
              <div className="dash-kpi-value">{it.result}</div>
              <div className="dash-kpi-label">{it.parameter}</div>
            </div>
          ))}
        </div>

        <div className="dash-two-col">
          <div className="dash-card">
            <div className="dash-card-title">Model Evaluation Summary</div>
            <table className="dash-table compact">
              <tbody>
                <tr><td>Architecture</td><td><b>{mm.architecture || "U-Net"}</b></td></tr>
                <tr><td>Classes</td><td><b>{mm.num_classes ?? 9}</b></td></tr>
                <tr><td>Input / Labels</td><td><b>{mm.backbone_source || "Sentinel-2 / Dynamic World"}</b></td></tr>
                <tr><td>Test mIoU (from CSV)</td><td><b className="dash-highlight">{mm.test_miou || "—"}</b></td></tr>
                <tr><td>CRS / Resolution</td><td><b>{mm.crs || "EPSG:32643"} · {mm.resolution_m ?? 10} m</b></td></tr>
                <tr>
                  <td>Checkpoint Status</td>
                  <td><b>{data.overview?.model?.exists ? `Available (${fmtBytes(data.overview.model.size_bytes)})` : "Missing"}</b></td>
                </tr>
              </tbody>
            </table>
            <p className="hint" style={{ marginTop: 8 }}>
              Live U-Net inference will be integrated in Stage 5 after confirming the exact architecture and preprocessing code.
            </p>
          </div>

          <div className="dash-card">
            <div className="dash-card-title">Vector Spatial Summary &amp; Topology Snapshot</div>
            {sp ? (
              <table className="dash-table compact">
                <tbody>
                  <tr><td>Buildings (valid)</td><td><b>{fmtNum(sp.buildings.valid_count, 0)}</b></td></tr>
                  <tr><td>Built-up footprint (union)</td><td><b>{fmtNum(sp.buildings.union_area_m2, 1)} m²</b></td></tr>
                  <tr><td>Roads (OSM + predicted)</td><td><b>{fmtNum(sp.roads.count, 0)} seg ({fmtNum(sp.roads.total_length_km, 2)} km)</b></td></tr>
                  <tr>
                    <td>Within 50 m / 100 m of road</td>
                    <td><b>{sp.accessibility.within_50m_pct ?? "—"}% / {sp.accessibility.within_100m_pct ?? "—"}%</b></td>
                  </tr>
                  <tr>
                    <td>Settlements (poorly connected)</td>
                    <td><b>{sp.accessibility.settlements ?? "—"} ({sp.accessibility.poorly_connected_settlements ?? "—"} poor)</b></td>
                  </tr>
                  <tr>
                    <td>Overlapping building pairs (&gt;1 m²)</td>
                    <td><b>{topo ? fmtNum(topo.overlapping_building_pairs, 0) : "—"}</b></td>
                  </tr>
                </tbody>
              </table>
            ) : <p className="hint">Unavailable.</p>}
          </div>
        </div>

        <div className="dash-two-col">
          <VisualCard
            visual={visualByKey.final_dashboard}
            title="Final Analysis Dashboard"
            subtitle="Jammu_Final_Analysis_Dashboard.png"
            onZoom={setLightbox}
          />
          <VisualCard
            visual={visualByKey.final_presentation_map}
            title="Final Presentation Map"
            subtitle="Jammu_Final_Presentation_Map.png"
            onZoom={setLightbox}
          />
        </div>

        <div className="dash-card">
          <div className="dash-card-title">Download Center (Reports, CSV Statistics &amp; Maps)</div>

          <div className="dash-download-group">
            <div className="dash-subtitle">Documents &amp; Reports</div>
            <div className="dash-dl-list">
              <a className="dash-dl-item" href={`${api.BASE}/report?window=all`} target="_blank" rel="noreferrer">
                <span>Spatial Summary Report (Live HTML / Print to PDF)</span>
                <span className="dash-badge ok">Live</span>
              </a>
              {(data.files?.documents || []).map((doc) => (
                <a key={doc.filename} className="dash-dl-item" href={api.assetUrl(doc.download_url)} download={doc.filename}>
                  <span>{doc.filename}</span>
                  <span className="dash-badge ok">{fmtBytes(doc.size_bytes)}</span>
                </a>
              ))}
              {missingDocs.map((name) => (
                <div key={name} className="dash-dl-item missing">
                  <span>{name} — place file inside <code>backend/reports/</code> to enable download</span>
                  <span className="dash-badge warn">Missing</span>
                </div>
              ))}
            </div>
          </div>

          <div className="dash-download-group">
            <div className="dash-subtitle">CSV Statistics ({data.files?.statistics?.length || 0})</div>
            <div className="dash-dl-grid">
              {(data.files?.statistics || []).map((f) => (
                <a key={f.filename} className="dash-dl-item" href={api.assetUrl(f.download_url)} download={f.filename}>
                  <span className="dash-truncate">{f.filename}</span>
                  <span className="dash-badge">{fmtBytes(f.size_bytes)}</span>
                </a>
              ))}
            </div>
          </div>

          <div className="dash-download-group">
            <div className="dash-subtitle">Generated Maps &amp; Charts ({data.files?.visuals?.length || 0})</div>
            <div className="dash-dl-grid">
              {(data.files?.visuals || []).map((f) => (
                <a key={f.filename} className="dash-dl-item" href={api.assetUrl(f.download_url)} download={f.filename}>
                  <span className="dash-truncate">{f.filename}</span>
                  <span className="dash-badge">{fmtBytes(f.size_bytes)}</span>
                </a>
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  };

  const renderLandCover = () => {
    const scopeData = data.landCover?.[lcScope];
    const rows = scopeData?.rows || [];
    const totals = scopeData?.totals;
    const maxPct = Math.max(1, ...rows.map((r) => Number(r.percentage || 0)));

    return (
      <div className="dash-section">
        <div className="dash-section-head">
          <div>
            <h3>U-Net Land-Cover Classification (9 Dynamic World Classes)</h3>
            <p className="hint">
              Source: <code>{scopeData?.source_file}</code> · Total: <b>{fmtNum(totals?.total_area_km2, 3)} km²</b> ({fmtNum(totals?.total_pixels, 0)} px)
            </p>
          </div>
          <div className="dash-btn-row">
            <div className="dash-seg">
              <button type="button" className={lcScope === "clipped" ? "active" : ""} onClick={() => setLcScope("clipped")}>
                District Clipped
              </button>
              <button type="button" className={lcScope === "full" ? "active" : ""} onClick={() => setLcScope("full")}>
                Full Prediction
              </button>
            </div>
            <button
              type="button"
              className="dash-action-btn"
              onClick={() => onViewRasterOnMap(lcScope === "clipped" ? "land_cover_clipped" : "land_cover_prediction")}
            >
              View on Map
            </button>
          </div>
        </div>

        <div className="dash-card">
          <div className="dash-card-title">Class Distribution (%)</div>
          <div className="dash-bar-list">
            {rows.map((r) => (
              <div className="dash-bar-row" key={r.class_id}>
                <div className="dash-bar-label">
                  <span className="dot" style={{ background: r.color }} />
                  <span>{r.class_id}. {r.name}</span>
                </div>
                <div className="dash-bar-track">
                  <div
                    className="dash-bar-fill"
                    style={{
                      width: `${(Number(r.percentage || 0) / maxPct) * 100}%`,
                      background: r.color,
                    }}
                  />
                </div>
                <div className="dash-bar-val">
                  <b>{fmtNum(r.percentage, 2)}%</b> · {fmtNum(r.area_km2, 2)} km²
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="dash-card dash-table-wrap">
          <div className="dash-card-title">Class-wise Area Statistics</div>
          <table className="dash-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Land Cover Class</th>
                <th className="num">Pixels</th>
                <th className="num">Area (ha)</th>
                <th className="num">Area (km²)</th>
                <th className="num">Share (%)</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.class_id}>
                  <td>{r.class_id}</td>
                  <td><span className="dot" style={{ background: r.color, marginRight: 8 }} />{r.name}</td>
                  <td className="num">{fmtNum(r.pixels, 0)}</td>
                  <td className="num">{fmtNum(r.area_ha, 2)}</td>
                  <td className="num">{fmtNum(r.area_km2, 3)}</td>
                  <td className="num"><b>{fmtNum(r.percentage, 2)}%</b></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="dash-three-col">
          <VisualCard visual={visualByKey.land_cover_map} title="Land Cover Map" subtitle="Jammu_Final_LandCover_Map.png" onZoom={setLightbox} />
          <VisualCard visual={visualByKey.land_cover_bar} title="Area Bar Chart" subtitle="Jammu_LandCover_BarChart.png" onZoom={setLightbox} />
          <VisualCard visual={visualByKey.land_cover_pie} title="Area Pie Chart" subtitle="Jammu_LandCover_PieChart.png" onZoom={setLightbox} />
        </div>
      </div>
    );
  };

  const renderChangeDetection = () => {
    const ch = data.change;
    const tm = ch?.transition_matrix;
    const totals = tm?.totals;
    const top10 = tm?.top_transitions || [];
    const maxTop = Math.max(1, ...top10.map((t) => t.area_km2));
    const maxOffDiag = Math.max(
      1,
      ...(tm?.matrix || []).flatMap((row, rIdx) =>
        row.counts.filter((_, cIdx) => cIdx !== rIdx)
      )
    );

    return (
      <div className="dash-section">
        <div className="dash-section-head">
          <div>
            <h3>Land-Cover Change Detection (2024–2025)</h3>
            <p className="hint">Sources: <code>{ch?.source_file}</code> &amp; <code>{tm?.source_file}</code></p>
          </div>
          <button type="button" className="dash-action-btn" onClick={() => onViewRasterOnMap("land_cover_change")}>
            View Change Map on Leaflet
          </button>
        </div>

        {totals && (
          <div className="dash-kpi-grid four">
            <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(totals.total_area_km2, 2)} km²</div><div className="dash-kpi-label">Total Analysed Area</div></div>
            <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(totals.unchanged_area_km2, 2)} km²</div><div className="dash-kpi-label">Unchanged Area</div></div>
            <div className="dash-kpi warn"><div className="dash-kpi-value">{fmtNum(totals.changed_area_km2, 2)} km²</div><div className="dash-kpi-label">Changed Area (2024→2025)</div></div>
            <div className="dash-kpi warn"><div className="dash-kpi-value">{fmtNum(totals.changed_pct, 2)}%</div><div className="dash-kpi-label">Share Changed</div></div>
          </div>
        )}

        <div className="dash-card dash-table-wrap">
          <div className="dash-card-title">Class-wise Net Area Change (2024 → 2025)</div>
          <table className="dash-table">
            <thead>
              <tr>
                <th>Land Cover Class</th>
                <th className="num">2024 (km²)</th>
                <th className="num">2025 (km²)</th>
                <th className="num">Change (km²)</th>
                <th className="num">Change (%)</th>
              </tr>
            </thead>
            <tbody>
              {(ch?.class_changes || []).map((c) => {
                const pos = c.area_change_km2 > 0;
                const neg = c.area_change_km2 < 0;
                return (
                  <tr key={c.class_id}>
                    <td><span className="dot" style={{ background: c.color, marginRight: 8 }} />{c.name}</td>
                    <td className="num">{fmtNum(c.area_2024_km2, 3)}</td>
                    <td className="num">{fmtNum(c.area_2025_km2, 3)}</td>
                    <td className={`num ${pos ? "txt-gain" : neg ? "txt-loss" : ""}`}>
                      <b>{pos ? "+" : ""}{fmtNum(c.area_change_km2, 3)}</b>
                    </td>
                    <td className={`num ${pos ? "txt-gain" : neg ? "txt-loss" : ""}`}>
                      {c.pct_change !== null ? `${c.pct_change > 0 ? "+" : ""}${fmtNum(c.pct_change, 2)}%` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="dash-card">
          <div className="dash-card-title">Top 10 Land-Cover Transitions (2024 → 2025)</div>
          <div className="dash-bar-list">
            {top10.map((t, idx) => (
              <div className="dash-bar-row wide" key={`${t.from_class}-${t.to_class}`}>
                <div className="dash-bar-label">
                  <span className="dash-rank">{idx + 1}</span>
                  <span className="dot" style={{ background: t.from_color }} />
                  <span>{shortClass(t.from_class)}</span>
                  <span className="dash-arrow">→</span>
                  <span className="dot" style={{ background: t.to_color }} />
                  <span>{shortClass(t.to_class)}</span>
                </div>
                <div className="dash-bar-track">
                  <div className="dash-bar-fill" style={{ width: `${(t.area_km2 / maxTop) * 100}%`, background: t.to_color }} />
                </div>
                <div className="dash-bar-val"><b>{fmtNum(t.area_km2, 3)} km²</b></div>
              </div>
            ))}
          </div>
        </div>

        <div className="dash-card">
          <div className="dash-visual-head">
            <div>
              <div className="dash-card-title">Transition Matrix (Rows: 2024 → Columns: 2025)</div>
              <div className="hint" style={{ margin: 0 }}>Diagonal = persistent pixels; shaded off-diagonal = transitions</div>
            </div>
            <div className="dash-seg">
              <button type="button" className={matrixUnit === "km2" ? "active" : ""} onClick={() => setMatrixUnit("km2")}>km²</button>
              <button type="button" className={matrixUnit === "px" ? "active" : ""} onClick={() => setMatrixUnit("px")}>Pixels</button>
            </div>
          </div>
          <div className="dash-matrix-wrap">
            <table className="dash-table matrix">
              <thead>
                <tr>
                  <th>2024 \ 2025</th>
                  {(tm?.labels || []).map((lbl) => (
                    <th key={lbl} className="num" title={lbl}>{shortClass(lbl)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(tm?.matrix || []).map((row, rIdx) => (
                  <tr key={row.from_class}>
                    <td className="matrix-row-lbl" title={row.from_class}><b>{shortClass(row.from_class)}</b></td>
                    {row.counts.map((px, cIdx) => {
                      const isDiag = rIdx === cIdx;
                      const intensity = !isDiag && px > 0 ? Math.min(0.65, Math.sqrt(px / maxOffDiag) * 0.65) : 0;
                      const style = isDiag
                        ? { background: "rgba(14, 131, 136, 0.14)", fontWeight: 700 }
                        : intensity > 0
                        ? { background: `rgba(239, 68, 68, ${intensity.toFixed(2)})`, color: intensity > 0.4 ? "#fff" : "inherit" }
                        : {};
                      const val = matrixUnit === "km2" ? (px * 0.0001).toFixed(2) : px.toLocaleString();
                      return (
                        <td key={cIdx} className="num" style={style} title={`${row.from_class} → ${tm.labels[cIdx]}: ${px.toLocaleString()} px (${(px * 0.0001).toFixed(3)} km²)`}>
                          {val}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="dash-two-col">
          <VisualCard visual={visualByKey.change_detection_map} title="Change Detection Map" subtitle="Jammu_LandCover_Change_Detection_2024_2025.png" onZoom={setLightbox} />
          <VisualCard visual={visualByKey.top10_transitions} title="Top 10 Transitions Chart" subtitle="Jammu_Top10_LandCover_Transitions.png" onZoom={setLightbox} />
        </div>
      </div>
    );
  };

  const renderBuiltUp = () => {
    const bu = data.builtUp;
    const maxSrc = Math.max(1, ...(bu?.expansion_sources || []).map((x) => x.area_km2));
    const maxDst = Math.max(1, ...(bu?.converted_to || []).map((x) => x.area_km2));

    return (
      <div className="dash-section">
        <div className="dash-section-head">
          <div>
            <h3>Built-up Expansion Analysis (2024–2025)</h3>
            <p className="hint">Derived from transition matrix &amp; land-cover change CSVs.</p>
          </div>
          <button type="button" className="dash-action-btn" onClick={() => onViewRasterOnMap("built_up_expansion")}>
            View Built-up Overlay on Map
          </button>
        </div>

        <div className="dash-kpi-grid four">
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(bu?.built_up_2024_km2, 3)} km²</div><div className="dash-kpi-label">Built-up 2024</div></div>
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(bu?.built_up_2025_km2, 3)} km²</div><div className="dash-kpi-label">Built-up 2025</div></div>
          <div className="dash-kpi warn"><div className="dash-kpi-value">+{fmtNum(bu?.net_change_km2, 3)} km²</div><div className="dash-kpi-label">Net Expansion ({fmtNum(bu?.pct_change, 2)}%)</div></div>
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(bu?.persistent_built_up_km2, 3)} km²</div><div className="dash-kpi-label">Persistent Built-up</div></div>
        </div>

        <div className="dash-kpi-grid two">
          <div className="dash-kpi gain"><div className="dash-kpi-value">{fmtNum(bu?.new_built_up_km2, 3)} km²</div><div className="dash-kpi-label">Gross New Built-up ({fmtNum(bu?.new_built_up_pixels, 0)} px)</div></div>
          <div className="dash-kpi loss"><div className="dash-kpi-value">{fmtNum(bu?.lost_built_up_km2, 3)} km²</div><div className="dash-kpi-label">Built-up Converted / Loss ({fmtNum(bu?.lost_built_up_pixels, 0)} px)</div></div>
        </div>

        <div className="dash-two-col">
          <div className="dash-card">
            <div className="dash-card-title">Where New Built-up Came From (2024 → 2025)</div>
            <div className="dash-bar-list">
              {(bu?.expansion_sources || []).map((s) => (
                <div className="dash-bar-row" key={s.class}>
                  <div className="dash-bar-label"><span className="dot" style={{ background: s.color }} />{s.class}</div>
                  <div className="dash-bar-track"><div className="dash-bar-fill" style={{ width: `${(s.area_km2 / maxSrc) * 100}%`, background: s.color }} /></div>
                  <div className="dash-bar-val"><b>{fmtNum(s.area_km2, 3)} km²</b></div>
                </div>
              ))}
            </div>
          </div>
          <div className="dash-card">
            <div className="dash-card-title">Built-up Converted To Other Classes</div>
            <div className="dash-bar-list">
              {(bu?.converted_to || []).map((s) => (
                <div className="dash-bar-row" key={s.class}>
                  <div className="dash-bar-label"><span className="dot" style={{ background: s.color }} />{s.class}</div>
                  <div className="dash-bar-track"><div className="dash-bar-fill" style={{ width: `${(s.area_km2 / maxDst) * 100}%`, background: s.color }} /></div>
                  <div className="dash-bar-val"><b>{fmtNum(s.area_km2, 3)} km²</b></div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <VisualCard
          visual={visualByKey.built_up_expansion_map}
          title="Built-up Expansion Map Figure"
          subtitle="Jammu_BuiltUp_Expansion_2024_2025.png (use interactive GeoTIFF overlay on Map View)"
          onZoom={setLightbox}
        />
      </div>
    );
  };

  const renderVegetation = () => {
    const veg = data.vegetation?.vegetation_change;
    const ndvi = data.vegetation?.ndvi_change;
    const vegRows = veg?.rows || [];
    const ndviRows = ndvi?.rows || [];

    const vegColor = (m) => {
      if (m === "Vegetation Gain") return "#16a34a";
      if (m === "Vegetation Loss") return "#dc2626";
      if (m === "Persistent Vegetation") return "#166534";
      return "#94a3b8";
    };
    const ndviColor = (c) => {
      if (c === "NDVI Increase") return "#1a9850";
      if (c === "NDVI Decrease") return "#d73027";
      return "#ca8a04";
    };

    const maxVeg = Math.max(1, ...vegRows.map((r) => Number(r.area_km2 || 0)));

    return (
      <div className="dash-section">
        <div className="dash-section-head">
          <div>
            <h3>Vegetation &amp; NDVI Change Analysis (2024–2025)</h3>
            <p className="hint">Sources: <code>{veg?.source_file}</code> &amp; <code>{ndvi?.source_file}</code></p>
          </div>
          <button type="button" className="dash-action-btn" onClick={() => onViewRasterOnMap("vegetation_change")}>
            View Vegetation Overlay on Map
          </button>
        </div>

        <div className="dash-kpi-grid four">
          <div className="dash-kpi gain"><div className="dash-kpi-value">{veg?.net_change_km2 >= 0 ? "+" : ""}{fmtNum(veg?.net_change_km2, 3)} km²</div><div className="dash-kpi-label">Net Vegetation Change</div></div>
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(ndvi?.mean_ndvi_2024, 4)}</div><div className="dash-kpi-label">Mean NDVI (2024)</div></div>
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(ndvi?.mean_ndvi_2025, 4)}</div><div className="dash-kpi-label">Mean NDVI (2025)</div></div>
          <div className="dash-kpi gain"><div className="dash-kpi-value">{ndvi?.mean_ndvi_delta >= 0 ? "+" : ""}{fmtNum(ndvi?.mean_ndvi_delta, 4)}</div><div className="dash-kpi-label">Mean NDVI Delta</div></div>
        </div>

        <div className="dash-two-col">
          <div className="dash-card">
            <div className="dash-card-title">Vegetation Gain / Loss / Persistence</div>
            <div className="dash-bar-list">
              {vegRows.map((r) => (
                <div className="dash-bar-row" key={r.metric}>
                  <div className="dash-bar-label"><span className="dot" style={{ background: vegColor(r.metric) }} />{r.metric}</div>
                  <div className="dash-bar-track"><div className="dash-bar-fill" style={{ width: `${(r.area_km2 / maxVeg) * 100}%`, background: vegColor(r.metric) }} /></div>
                  <div className="dash-bar-val"><b>{fmtNum(r.area_km2, 3)} km²</b></div>
                </div>
              ))}
            </div>
          </div>

          <div className="dash-card">
            <div className="dash-card-title">NDVI Change Categories</div>
            <div className="dash-bar-list">
              {ndviRows.map((r) => (
                <div className="dash-bar-row" key={r.category}>
                  <div className="dash-bar-label"><span className="dot" style={{ background: ndviColor(r.category) }} />{r.category}</div>
                  <div className="dash-bar-track"><div className="dash-bar-fill" style={{ width: `${Number(r.percentage || 0)}%`, background: ndviColor(r.category) }} /></div>
                  <div className="dash-bar-val"><b>{fmtNum(r.percentage, 2)}%</b> · {fmtNum(r.area_km2, 2)} km²</div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="dash-three-col">
          <VisualCard visual={visualByKey.vegetation_change_map} title="Vegetation Change Map" subtitle="Jammu_Vegetation_Change_2024_2025.png" onZoom={setLightbox} />
          <VisualCard visual={visualByKey.ndvi_change_map} title="NDVI Change Map" subtitle="Jammu_NDVI_Change_Map_2024_2025.png" onZoom={setLightbox} />
          <VisualCard visual={visualByKey.ndvi_comparison_chart} title="Mean NDVI Comparison" subtitle="Jammu_Mean_NDVI_Comparison.png" onZoom={setLightbox} />
        </div>
      </div>
    );
  };

  const renderSpatial = () => {
    const sp = data.spatial;
    if (!sp) return <p className="hint">Spatial report unavailable.</p>;
    const topo = sp.topology;

    return (
      <div className="dash-section">
        <div className="dash-section-head">
          <div>
            <h3>Spatial Summary &amp; Topology Validation</h3>
            <p className="hint">Live data matching <code>GET /api/report?window=all</code> (metric CRS: EPSG:32643 · storage: {sp.storage}).</p>
          </div>
          <div className="dash-btn-row">
            <a className="dash-action-btn" href={`${api.BASE}/report?window=all`} target="_blank" rel="noreferrer">
              Open Printable HTML Report
            </a>
            <button type="button" className="dash-action-btn secondary" onClick={loadAll}>
              Refresh Data
            </button>
          </div>
        </div>

        {sp.warnings?.length > 0 && (
          <div className="dash-warn-box">
            <strong>Data warnings</strong>
            <ul>{sp.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
          </div>
        )}

        <div className="dash-kpi-grid four">
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(sp.buildings.valid_count, 0)}</div><div className="dash-kpi-label">Buildings (Valid)</div></div>
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(sp.buildings.union_area_m2, 1)} m²</div><div className="dash-kpi-label">Built-up Area (Union)</div></div>
          <div className="dash-kpi"><div className="dash-kpi-value">{fmtNum(sp.roads.count, 0)} ({fmtNum(sp.roads.total_length_km, 2)} km)</div><div className="dash-kpi-label">Roads (Total Length)</div></div>
          <div className="dash-kpi"><div className="dash-kpi-value">{sp.accessibility.within_100m_pct ?? "—"}%</div><div className="dash-kpi-label">Within 100 m of Road</div></div>
        </div>

        <div className="dash-two-col">
          <div className="dash-card">
            <div className="dash-card-title">Buildings &amp; Roads Breakdown</div>
            <table className="dash-table compact">
              <tbody>
                <tr><td>Total buildings</td><td><b>{fmtNum(sp.buildings.count, 0)}</b></td></tr>
                <tr><td>Deduplicated union area</td><td><b>{fmtNum(sp.buildings.union_area_m2, 1)} m²</b></td></tr>
                <tr><td>Raw summed area</td><td><b>{fmtNum(sp.buildings.raw_area_m2, 1)} m²</b></td></tr>
                <tr><td>Overlap avoided</td><td><b>{fmtNum(sp.buildings.overlap_removed_m2, 1)} m²</b></td></tr>
                {Object.entries(sp.buildings.sources || {}).map(([k, v]) => (
                  <tr key={`b-${k}`}><td>&nbsp;&nbsp;Building source: {k}</td><td><b>{fmtNum(v, 0)}</b></td></tr>
                ))}
                <tr><td>Total road segments</td><td><b>{fmtNum(sp.roads.count, 0)} ({fmtNum(sp.roads.total_length_km, 2)} km)</b></td></tr>
                {Object.entries(sp.roads.by_source || {}).map(([k, v]) => (
                  <tr key={`r-${k}`}><td>&nbsp;&nbsp;Road source: {k}</td><td><b>{fmtNum(v.count, 0)} ({fmtNum(v.length_km, 2)} km)</b></td></tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="dash-card">
            <div className="dash-card-title">Accessibility &amp; Topology Validation</div>
            <table className="dash-table compact">
              <tbody>
                <tr><td>Buildings analysed</td><td><b>{sp.accessibility.buildings_analysed ?? "N/A"}</b></td></tr>
                <tr><td>Within 50 m of road</td><td><b>{sp.accessibility.within_50m !== null ? `${fmtNum(sp.accessibility.within_50m, 0)} (${sp.accessibility.within_50m_pct}%)` : "N/A"}</b></td></tr>
                <tr><td>Within 100 m of road</td><td><b>{sp.accessibility.within_100m !== null ? `${fmtNum(sp.accessibility.within_100m, 0)} (${sp.accessibility.within_100m_pct}%)` : "N/A"}</b></td></tr>
                <tr><td>Mean distance to road</td><td><b>{sp.accessibility.mean_dist_m !== null ? `${fmtNum(sp.accessibility.mean_dist_m, 1)} m` : "N/A"}</b></td></tr>
                <tr><td>Settlements / poorly connected</td><td><b>{sp.accessibility.settlements ?? "N/A"} / {sp.accessibility.poorly_connected_settlements ?? "N/A"}</b></td></tr>
                <tr><td>Invalid buildings / roads</td><td><b>{topo ? `${topo.invalid_buildings} / ${topo.invalid_roads}` : "—"}</b></td></tr>
                <tr><td>Overlapping building pairs (&gt;1 m²)</td><td><b>{topo ? fmtNum(topo.overlapping_building_pairs, 0) : "—"}</b></td></tr>
                <tr><td>Road components (2 m snap)</td><td><b>{topo ? `${topo.road_components} (max ${fmtNum(topo.largest_road_component_km, 2)} km)` : "—"}</b></td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="dashboard">
      <div className="dash-topbar">
        <div>
          <h2>Jammu District GIS Analytics Dashboard</h2>
          <p className="hint" style={{ margin: 0 }}>
            Automated Urban Planning Intelligence · Real Sentinel-2, Dynamic World &amp; Vector Analysis Outputs
          </p>
        </div>
        <button type="button" className="dash-action-btn secondary" onClick={onBackToMap}>
          ← Back to Interactive Map
        </button>
      </div>

      <nav className="dash-tabs" aria-label="Dashboard sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`dash-tab ${tab === t.id ? "active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </nav>

      <div className="dash-body">
        {loading && <div className="dash-state"><span className="spinner dark" /> Loading actual GIS outputs…</div>}
        {!loading && error && (
          <div className="dash-warn-box">
            <strong>Error loading dashboard:</strong> {error}
            <button type="button" className="dash-action-btn" style={{ marginTop: 8 }} onClick={loadAll}>Retry</button>
          </div>
        )}
        {!loading && !error && (
          <>
            {tab === "overview" && renderOverview()}
            {tab === "landcover" && renderLandCover()}
            {tab === "change" && renderChangeDetection()}
            {tab === "builtup" && renderBuiltUp()}
            {tab === "vegetation" && renderVegetation()}
            {tab === "spatial" && renderSpatial()}
          </>
        )}
      </div>

      {lightbox && (
        <div className="dash-lightbox" role="dialog" aria-label={lightbox.title} onClick={() => setLightbox(null)}>
          <div className="dash-lightbox-inner" onClick={(e) => e.stopPropagation()}>
            <div className="ndvi-modal-head">
              <div>
                <strong>{lightbox.title}</strong>
                <div className="ndvi-modal-sub">{lightbox.filename}</div>
              </div>
              <button type="button" className="ndvi-close" onClick={() => setLightbox(null)} aria-label="Close preview">×</button>
            </div>
            <img src={lightbox.src} alt={lightbox.title} className="dash-lightbox-img" />
          </div>
        </div>
      )}
    </div>
  );
}
