import { memo, useEffect, useMemo } from "react";
import { MapContainer, TileLayer, GeoJSON, ImageOverlay, Pane, useMap } from "react-leaflet";
import L from "leaflet";
import { assetUrl } from "../api";
import { JAMMU_DISTRICT_BOUNDS, JAMMU_DISTRICT_CENTER, getLayerStyle, popupHtml, sortLayerNames } from "../layerStyles";

// Zooms the map to visible vector layers and/or visible georeferenced rasters
function FitToData({
  layers,
  visible,
  rasters,
  rasterVisible,
  livePrediction,
  signal,
  rasterSignal,
  predSignal,
}) {
  const map = useMap();

  useEffect(() => {
    if (!signal) return;
    let bounds = L.latLngBounds([]);
    Object.entries(layers).forEach(([name, data]) => {
      if (visible[name] && data?.features?.length) {
        const b = L.geoJSON(data).getBounds();
        if (b.isValid()) bounds.extend(b);
      }
    });
    rasters.forEach((r) => {
      if (rasterVisible[r.id] && r.leaflet_bounds) {
        bounds.extend(r.leaflet_bounds);
      }
    });
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [24, 24] });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signal]);

  useEffect(() => {
    if (!rasterSignal) return;
    let bounds = L.latLngBounds([]);
    rasters.forEach((r) => {
      if (r.available && r.leaflet_bounds && (rasterVisible[r.id] || !Object.values(rasterVisible).some(Boolean))) {
        bounds.extend(r.leaflet_bounds);
      }
    });
    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [24, 24] });
    } else {
      map.fitBounds(JAMMU_DISTRICT_BOUNDS, { padding: [24, 24] });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rasterSignal]);

  useEffect(() => {
    if (!predSignal || !livePrediction?.leaflet_bounds) return;
    map.fitBounds(livePrediction.leaflet_bounds, { padding: [24, 24] });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [predSignal]);

  return null;
}

const VectorLayerGroup = memo(function VectorLayerGroup({ layers, visible, refreshId }) {
  const names = useMemo(
    () => sortLayerNames(Object.keys(layers)).filter((n) => visible[n]),
    [layers, visible]
  );

  return names.map((name) => (
    <GeoJSON
      key={`${name}-${refreshId}`}
      data={layers[name]}
      style={getLayerStyle(name)}
      onEachFeature={(feature, layer) => {
        const html = popupHtml(feature);
        if (html) layer.bindPopup(html);
      }}
    />
  ));
});

export default function MapView({
  layers,
  visible,
  rasters = [],
  rasterVisible = {},
  rasterOpacity = {},
  livePrediction = null,
  livePredVisible = false,
  livePredOpacity = 0.85,
  refreshId,
  fitSignal,
  fitRasterSignal,
  fitPredSignal,
}) {
  const activeRasters = useMemo(
    () =>
      [...rasters]
        .filter((r) => r.available && r.georeferenced && rasterVisible[r.id] && r.leaflet_bounds && r.overlay_url)
        .sort((a, b) => (a.z_order ?? 0) - (b.z_order ?? 0)),
    [rasters, rasterVisible]
  );

  return (
    <MapContainer
      center={JAMMU_DISTRICT_CENTER}
      zoom={10}
      bounds={JAMMU_DISTRICT_BOUNDS}
      boundsOptions={{ padding: [24, 24] }}
      preferCanvas
      className="map"
    >
      <TileLayer
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        attribution="&copy; OpenStreetMap contributors"
      />
      <Pane name="gis-rasters" style={{ zIndex: 350 }}>
        {activeRasters.map((r) => (
          <ImageOverlay
            key={r.id}
            url={assetUrl(r.overlay_url)}
            bounds={r.leaflet_bounds}
            opacity={rasterOpacity[r.id] ?? r.default_opacity ?? 0.8}
            zIndex={r.z_order ?? 1}
            pane="gis-rasters"
          />
        ))}
        {livePrediction?.leaflet_bounds && livePredVisible && (
          <ImageOverlay
            key={`live-${livePrediction.prediction_id}`}
            url={assetUrl(livePrediction.overlay_url)}
            bounds={livePrediction.leaflet_bounds}
            opacity={livePredOpacity}
            zIndex={10}
            pane="gis-rasters"
          />
        )}
      </Pane>
      <VectorLayerGroup layers={layers} visible={visible} refreshId={refreshId} />
      <FitToData
        layers={layers}
        visible={visible}
        rasters={rasters}
        rasterVisible={rasterVisible}
        livePrediction={livePrediction}
        signal={fitSignal}
        rasterSignal={fitRasterSignal}
        predSignal={fitPredSignal}
      />
    </MapContainer>
  );
}
