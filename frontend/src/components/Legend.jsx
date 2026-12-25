import { useState } from "react";
import { COLORS } from "../layerStyles";

const VECTOR_ITEMS = [
  { label: "Buildings (Verified: OSM + Open Buildings)", color: COLORS.building, type: "fill" },
  { label: "Roads (Verified: OSM + Predicted)", color: COLORS.road, type: "line" },
  { label: "Buildings (Classical RGB)", color: COLORS.buildingClassical, type: "outline" },
  { label: "Roads (Classical RGB)", color: COLORS.roadClassical, type: "line" },
  { label: "Well-connected buildings", color: COLORS.good, type: "fill" },
  { label: "Poorly connected buildings", color: COLORS.poor, type: "fill" },
  { label: "Poorly connected settlement", color: COLORS.settlementPoor, type: "outline" },
  { label: "Other settlement", color: COLORS.settlementOk, type: "outline" },
  { label: "Vegetation loss", color: COLORS.vegLoss, type: "fill" },
  { label: "Vegetation gain", color: COLORS.vegGain, type: "fill" },
  { label: "New (candidate)", color: COLORS.changeNew, type: "outline" },
  { label: "Lost (candidate)", color: COLORS.changeLost, type: "outline" },
];

export default function Legend({
  rasters = [],
  figures = [],
  rasterVisible = {},
  showNdviFigure = false,
  livePrediction = null,
  livePredVisible = false,
}) {
  const [showVector, setShowVector] = useState(false);

  // Deduplicate identical land-cover legends if both clipped and full are active
  const activeRasterLegends = [];
  const seenGroups = new Set();
  rasters.forEach((r) => {
    if (!r.available || !rasterVisible[r.id] || !r.legend?.length) return;
    if (r.group === "land_cover") {
      if (seenGroups.has("land_cover")) return;
      seenGroups.add("land_cover");
      activeRasterLegends.push({
        key: "land_cover",
        title: "Land Cover (9 Classes)",
        items: r.legend,
      });
    } else {
      activeRasterLegends.push({
        key: r.id,
        title: r.short_title || r.title,
        items: r.legend,
      });
    }
  });

  if (livePrediction && livePredVisible && livePrediction.legend?.length && !seenGroups.has("land_cover")) {
    activeRasterLegends.unshift({
      key: "live_prediction",
      title: "Live U-Net Prediction (9 Classes)",
      items: livePrediction.legend,
    });
  }

  if (showNdviFigure) {
    const ndviFig = figures.find((f) => f.id === "ndvi_change");
    if (ndviFig?.legend?.length) {
      activeRasterLegends.push({
        key: ndviFig.id,
        title: "NDVI Change (2024–2025)",
        items: ndviFig.legend,
      });
    }
  }

  return (
    <div className="legend">
      {activeRasterLegends.map((sec) => (
        <div className="legend-section" key={sec.key}>
          <div className="legend-title">{sec.title}</div>
          {sec.items.map((item) => (
            <div className="legend-row" key={`${sec.key}-${item.value}`}>
              <span
                className={`swatch ${item.transparent ? "outline" : "fill"}`}
                style={
                  item.transparent
                    ? { borderColor: "#94a3b8", borderStyle: "dashed" }
                    : { background: item.color }
                }
              />
              <span>{item.label}</span>
            </div>
          ))}
        </div>
      ))}

      <div className="legend-section legend-vector-toggle">
        <button
          type="button"
          className="legend-toggle-btn"
          onClick={() => setShowVector((s) => !s)}
        >
          {showVector ? "Hide" : "Show"} vector legend
        </button>
        {(showVector || activeRasterLegends.length === 0) && (
          <div className="legend-vector-list">
            <div className="legend-title">Vector Layers</div>
            {VECTOR_ITEMS.map(({ label, color, type }) => (
              <div className="legend-row" key={label}>
                <span
                  className={`swatch ${type}`}
                  style={type === "outline" ? { borderColor: color } : { background: color }}
                />
                {label}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
