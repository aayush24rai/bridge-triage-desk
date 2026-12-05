/* Bridge map (Leaflet). Separate file on purpose: swap it for map/bridge-map.html (B2) when that is pushed.
 *
 * Interface the page uses (keep this small so the swap is easy):
 *   BridgeMap.init(elementId, { onSelect: (structure_number) => void })
 *   BridgeMap.setBridges(list)          // list items need: structure_number, lat, lon, group, bdept, town
 *   BridgeMap.setVisible(Set<string>)   // structure_numbers to show (the filtered list)
 *   BridgeMap.select(structure_number)  // highlight + pan
 *   BridgeMap.fitVisible()
 *   BridgeMap.view()                    // {zoom, bounds} for the bot context
 * If map/bridge-map.html is embedded in an iframe instead, implement these same six calls with postMessage.
 */
window.GROUP_META = {
  act:      { label: 'Act now',            color: '#d92d20' },
  contract: { label: 'Needs a contractor', color: '#f79009' },
  verify:   { label: 'Records disagree',   color: '#7c3aed' },
  plan:     { label: 'Plan',               color: '#eab308' },
  none:     { label: 'No action',          color: '#16a34a' },
  noreport: { label: 'No report on file',  color: '#8a94a0' },
};
window.BridgeMap = (() => {
  let map, layer, onSelect, markers = {}, bridges = [], visible = null, selected = null, ring = null;
  function style(b) {
    const sel = b.structure_number === selected;
    return { radius: sel ? 9 : 6, color: sel ? '#111' : 'rgba(0,0,0,.35)', weight: sel ? 3 : 1,
             fillColor: GROUP_META[b.group]?.color || '#999', fillOpacity: .9 };
  }
  function redraw() {
    layer.clearLayers(); markers = {};
    for (const b of bridges) {
      if (visible && !visible.has(b.structure_number)) continue;
      if (b.lat == null || b.lon == null) continue;
      const m = L.circleMarker([b.lat, b.lon], style(b)).addTo(layer);
      m.bindTooltip(`${b.bdept} · ${b.town}`);
      m.on('click', () => onSelect && onSelect(b.structure_number));
      markers[b.structure_number] = m;
    }
    if (selected && markers[selected]) markers[selected].bringToFront();
  }
  return {
    init(id, opts) {
      onSelect = opts.onSelect;
      map = L.map(id, { preferCanvas: true }).setView([42.2, -71.8], 8);
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; OpenStreetMap' }).addTo(map);
      layer = L.layerGroup().addTo(map);
      new ResizeObserver(() => map.invalidateSize()).observe(document.getElementById(id));
    },
    setBridges(list) { bridges = list; redraw(); },
    setVisible(set) { visible = set; redraw(); },
    select(sn) {
      selected = sn; redraw();
      const b = bridges.find(x => x.structure_number === sn);
      if (b && b.lat != null) map.panTo([b.lat, b.lon]);
    },
    fitVisible() {
      const pts = Object.values(markers).map(m => m.getLatLng());
      if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 12 });
    },
    view() {
      const bd = map.getBounds();
      return { zoom: map.getZoom(), bounds: { south: bd.getSouth(), west: bd.getWest(), north: bd.getNorth(), east: bd.getEast() } };
    },
  };
})();
