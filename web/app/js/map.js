/* Offline map: MapLibre GL draws vector tiles read from the local India .pmtiles file (no internet).
   Labels, roads and place names come from the tiles; fonts and icons are local copies in web/vendor/assets. */
const RakshaMap = (() => {
  const origin = location.origin;
  let map = null;
  let ready = false;
  let pending = null;
  let households = [], volunteers = [];
  let rankById = {}, scoreById = {};
  let onSelectCb = null, selectedId = "";

  function buildStyle() {
    const flavor = basemaps.namedFlavor("light");
    return {
      version: 8,
      glyphs: origin + "/web/vendor/assets/fonts/{fontstack}/{range}.pbf",
      sprite: origin + "/web/vendor/assets/sprites/light",
      sources: {
        protomaps: {
          type: "vector",
          url: "pmtiles://" + origin + "/tiles/india.pmtiles",
          attribution: "&copy; OpenStreetMap contributors &middot; Protomaps",
        },
      },
      layers: basemaps.layers("protomaps", flavor, { lang: "en" }),
    };
  }

  const featureCollection = (items, props) => ({
    type: "FeatureCollection",
    features: items.map((it) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: it.coords },
      properties: props(it.row),
    })),
  });

  function hhFeatures() {
    return featureCollection(
      households.map((h) => ({ coords: [h.lon, h.lat], row: h })),
      (h) => {
        const rank = rankById[h.id] || 0;
        return {
          id: h.id, name: h.name, ward: h.ward_id, status: h.status, age: h.age || "",
          flags: h.vulnerability_flags.join(", "),
          severity: h.vulnerability_flags.includes("bedridden") ? 2 : h.vulnerability_flags.length ? 1 : 0,
          real: h.is_simulated ? 0 : 1,
          rank, score: scoreById[h.id] || 0,
          top: rank > 0 && rank <= 5 ? 1 : 0,                 // the five most urgent households are drawn larger
          rankLabel: rank > 0 && rank <= 8 ? "#" + rank : "",
        };
      },
    );
  }

  function volFeatures() {
    return featureCollection(
      volunteers.map((v) => ({ coords: [v.base_lon, v.base_lat], row: v })),
      (v) => ({ id: v.id, name: v.name, available: v.available, real: v.is_simulated ? 0 : 1 }),
    );
  }

  function addLayers() {
    map.addSource("households", { type: "geojson", data: hhFeatures() });
    map.addSource("volunteers", { type: "geojson", data: volFeatures() });

    map.addLayer({
      id: "households", type: "circle", source: "households",
      paint: {
        "circle-color": ["match", ["get", "severity"], 2, "#c0392b", 1, "#e67e22", "#2c7be5"],
        "circle-radius": ["interpolate", ["linear"], ["zoom"],
          8, ["case", ["==", ["get", "top"], 1], 5, 3],
          13, ["case", ["==", ["get", "top"], 1], 9, 6],
          17, ["case", ["==", ["get", "top"], 1], 14, 10]],
        "circle-stroke-color": ["case", ["==", ["get", "real"], 1], "#111111", "#ffffff"],
        "circle-stroke-width": ["case", ["==", ["get", "real"], 1], 3, 1.5],
      },
    });
    map.addLayer({                                   // a ring around the household selected in the queue
      id: "households-selected", type: "circle", source: "households", filter: ["==", ["get", "id"], ""],
      paint: {
        "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#1c2330", "circle-stroke-width": 3,
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 9, 13, 14, 17, 20],
      },
    });
    map.addLayer({
      id: "households-rank", type: "symbol", source: "households", minzoom: 9,
      filter: ["!=", ["get", "rankLabel"], ""],
      layout: {
        "text-field": ["get", "rankLabel"], "text-font": ["Noto Sans Medium"], "text-size": 13,
        "text-offset": [0, -1.3], "text-anchor": "bottom", "text-allow-overlap": true,
      },
      paint: { "text-color": "#8e1b10", "text-halo-color": "#ffffff", "text-halo-width": 2 },
    });
    map.addLayer({
      id: "households-label", type: "symbol", source: "households", minzoom: 14.5,
      layout: {
        "text-field": ["get", "name"], "text-font": ["Noto Sans Medium"], "text-size": 12,
        "text-offset": [0, 1.2], "text-anchor": "top", "text-optional": true,
      },
      paint: { "text-color": "#1c2330", "text-halo-color": "#ffffff", "text-halo-width": 1.6 },
    });
    map.addLayer({
      id: "volunteers", type: "circle", source: "volunteers",
      paint: {
        "circle-color": "#1e8e3e",
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 5, 13, 9, 17, 13],
        "circle-stroke-color": ["case", ["==", ["get", "real"], 1], "#111111", "#ffffff"],
        "circle-stroke-width": ["case", ["==", ["get", "real"], 1], 3, 2],
      },
    });

    map.on("click", "households", (e) => onSelectCb && onSelectCb(e.features[0].properties.id));
    map.on("click", "volunteers", (e) => showPopup(e.lngLat, e.features[0].properties, "volunteers"));
    for (const layer of ["households", "volunteers"]) {
      map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
      map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
    }
    applySelection();
    ready = true;
    applySelection();
    if (pending) { const p = pending; pending = null; p(); }
  }

  function showPopup(lngLat, p, layer) {
    const box = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `${p.name} (${p.id})`;
    const line = document.createElement("div");
    line.textContent = layer === "volunteers"
      ? `Volunteer${p.real ? " - real phone" : " - simulated"}`
      : `${p.rank ? "#" + p.rank + " (score " + p.score + ") - " : ""}${p.ward}${p.age ? ", age " + p.age : ""}` +
        `${p.flags ? " - " + p.flags : ""}${p.real ? " - real phone" : ""}`;
    box.append(title, line);
    new maplibregl.Popup({ closeButton: true }).setLngLat(lngLat).setDOMContent(box).addTo(map);
  }

  function init(onError, onSelect) {
    onSelectCb = onSelect;
    maplibregl.addProtocol("pmtiles", new pmtiles.Protocol().tile);
    map = new maplibregl.Map({
      container: "map", style: buildStyle(), center: [82.5, 22.5], zoom: 3.6, maxZoom: 19,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
    map.on("load", addLayers);
    map.on("error", (e) => onError && onError(e.error ? e.error.message : "map error"));
  }

  function setData(h, v) {
    households = h; volunteers = v;
    if (!ready) return;
    map.getSource("households").setData(hhFeatures());
    map.getSource("volunteers").setData(volFeatures());
  }

  function applySelection() {
    if (ready) map.setFilter("households-selected", ["==", ["get", "id"], selectedId]);
  }

  /* Ring the selected household (id "" clears it). With `fly`, centre the map on it. */
  function select(id, fly) {
    selectedId = id || "";
    applySelection();
    const h = households.find((x) => x.id === selectedId);
    if (fly && ready && h) map.easeTo({ center: [h.lon, h.lat], zoom: Math.max(map.getZoom(), 14), duration: 300 });
  }

  /* Called with the ranked queue: marks the most urgent households and numbers them on the map. */
  function setQueue(queue) {
    rankById = {}; scoreById = {};
    for (const q of queue) { rankById[q.id] = q.rank; scoreById[q.id] = q.score; }
    if (ready) map.getSource("households").setData(hhFeatures());
  }

  function showIndia() { map.easeTo({ center: [82.5, 22.5], zoom: 3.6, duration: 400 }); }

  function showWards() {
    const run = () => {
      const pts = households.map((h) => [h.lon, h.lat]).concat(volunteers.map((v) => [v.base_lon, v.base_lat]));
      if (!pts.length) return;
      const b = pts.reduce((bb, p) => bb.extend(p), new maplibregl.LngLatBounds(pts[0], pts[0]));
      map.fitBounds(b, { padding: 60, maxZoom: 14, duration: 500 });
    };
    ready ? run() : (pending = run);
  }

  function resize() { if (map) map.resize(); }

  return { init, setData, setQueue, select, showIndia, showWards, resize };
})();

/* The map as a React card. It is created once and kept alive (hidden, not removed) when the coordinator
   visits another page, because MapLibre cannot be started twice on the same page. */
(function () {
  const { useEffect, useRef, useState } = React;
  const { html, api, Icon } = RG;

  function MapCard({ households, volunteers, queue, selectedId, onSelect, visible }) {
    const [problem, setProblem] = useState("");
    const selectRef = useRef(onSelect);
    selectRef.current = onSelect;
    const centred = useRef(false);

    useEffect(() => {
      api.get("/api/map/info").then((i) => { if (!i.available) setProblem("The offline map file was not found."); }).catch(() => {});
      RakshaMap.init(
        (msg) => setProblem((p) => p || "Some map tiles could not load."),
        (id) => selectRef.current(id),
      );
    }, []);

    useEffect(() => {
      if (!households || !volunteers) return;
      RakshaMap.setData(households, volunteers);
      if (!centred.current) { centred.current = true; RakshaMap.showWards(); }
    }, [households, volunteers]);

    useEffect(() => { if (queue) RakshaMap.setQueue(queue); }, [queue]);
    useEffect(() => { RakshaMap.select(selectedId, true); }, [selectedId]);
    useEffect(() => { if (visible) RakshaMap.resize(); }, [visible]);

    return html`<section className="card map-card">
      <div className="card-head"><h2>Map</h2></div>
      <div id="map-wrap">
        <div id="map"></div>
        <div className="map-tools">
          <button className="btn btn-sm" onClick=${() => RakshaMap.showWards()}><${Icon} name="map" size=${14} /> Wards<//>
          <button className="btn btn-sm" onClick=${() => RakshaMap.showIndia()}>All India</button>
        </div>
        <div className="legend">
          <span><i className="dot" style=${{ background: "#c0392b" }}></i>bedridden</span>
          <span><i className="dot" style=${{ background: "#e67e22" }}></i>other need</span>
          <span><i className="dot" style=${{ background: "#2c7be5" }}></i>no flag</span>
          <span><i className="dot vol"></i>volunteer</span>
          <span><i className="dot ring"></i>real phone</span>
        </div>
        ${problem ? html`<div className="map-note">${problem}</div>` : null}
      </div>
    </section>`;
  }

  RG.MapCard = MapCard;
})();
