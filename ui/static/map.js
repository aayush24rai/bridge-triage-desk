/* Bridge map (Leaflet). Separate file on purpose: swap it for map/bridge-map.html (B2) when that is pushed.
 *
 * Interface the page uses (keep this small so the swap is easy):
 *   BridgeMap.init(elementId, { onSelect: (structure_number) => void })
 *   BridgeMap.setBridges(list)          // list items need: structure_number, lat, lon, group, bdept, town
 *   BridgeMap.setVisible(Set<string>)   // structure_numbers to show (the filtered list)
 *   BridgeMap.select(structure_number)  // jump to zoom ~15 (instant, or ≤0.25s pan if already nearby), open the pin popup, bigger highlighted pin
 *   BridgeMap.select(null)              // clear the selection and zoom back out to fit the visible pins
 *   BridgeMap.fitVisible()              // zoom out to fit visible pins (the page calls it when the group filter changes)
 *   BridgeMap.invalidate()              // call after the map container is shown or resized (mobile tabs)
 *   BridgeMap.view()                    // {zoom, bounds} for the bot context
 * If map/bridge-map.html is embedded in an iframe instead, implement these same calls with postMessage
 * and keep the select / select(null) / fitVisible behaviour above.
 *
 * Markers are L.circleMarker (fixed CSS pixels), never L.circle (metres, which blow up at zoom 15).
 *
 * Root cause of the "giant circles on zoom" bug:
 * Leaflet's SVG/Canvas renderer CSS-scales the whole overlay during zoom and flyTo
 * (Renderer._onZoom -> _updateTransform). circleMarker radius is in pixels, but that
 * overlay transform still enlarges every pin mid-flight. Rebuilding layers on zoomend
 * (clear + re-add) could also leave the transform stale, so pins stayed huge after the fly.
 *
 * Fix: prefer the canvas renderer; hide the overlay/popup panes for the duration of a
 * zoom; restyle existing markers in place — never rebuild them on zoomend.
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
  const ZOOM_SELECTED = 15, NEAR_PAN_SECONDS = 0.25;
  const R = 6, R_SEL = 9, R_RING = 14;
  let map, layer, onSelect, markers = {}, bridges = [], visible = null, selected = null, halo = null, pendingView = null;

  function mapReady() {
    if (!map) return false;
    const s = map.getSize();
    return s && s.x > 0 && s.y > 0;
  }
  function applyPending() {
    if (!pendingView || !mapReady()) return;
    const v = pendingView; pendingView = null;
    if (v.type === 'fly' || v.type === 'go') goTo(v.lat, v.lon);
    else if (v.type === 'fit') {
      const pts = Object.values(markers).map(m => m.getLatLng());
      if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 12 });
    }
  }

  function style(b) {
    const sel = b.structure_number === selected;
    return { radius: sel ? R_SEL : R, color: sel ? '#111' : 'rgba(0,0,0,.35)', weight: sel ? 2 : 1,
             fillColor: GROUP_META[b.group]?.color || '#999', fillOpacity: .95 };
  }
  function popupHtml(b) {
    const g = GROUP_META[b.group] || {};
    const safety = b._safety || (window.isSafetyAlert && window.isSafetyAlert(b));
    const alert = safety ? '<div class="pop-g" style="color:#d92d20">Safety alert</div>' : '';
    return `<div class="pop-id">${b.bdept} · ${b.town}</div><div class="pop-g"><span style="color:${g.color}">&#9679;</span> ${g.label || b.group}</div>${alert}`;
  }
  function isSafety(b) {
    return !!(b._safety || (window.isSafetyAlert && window.isSafetyAlert(b)));
  }
  function panes() {
    if (!map) return [];
    return ['overlayPane', 'markerPane', 'tooltipPane', 'popupPane']
      .map(n => map.getPane(n)).filter(Boolean);
  }
  function hidePins() {
    panes().forEach(p => p.classList.add('pins-hidden'));
  }
  function showPins(force) {
    // During a real zoom animation, stay hidden so CSS-scaled pins don't look huge.
    // Never stay hidden after an instant setView (zoomend can be skipped) or a cancelled fly.
    if (!force && map && map._animatingZoom) return;
    panes().forEach(p => p.classList.remove('pins-hidden'));
  }
  function goTo(lat, lon) {
    const dest = L.latLng(lat, lon);
    if (!mapReady()) {
      pendingView = { type: 'go', lat, lon };
      return;
    }
    const alreadyZoomed = Math.abs(map.getZoom() - ZOOM_SELECTED) < 0.6;
    const pt = map.latLngToContainerPoint(dest);
    const origin = map.latLngToContainerPoint(map.getCenter());
    const distPx = origin.distanceTo(pt);
    const size = map.getSize();
    const near = alreadyZoomed && distPx <= Math.max(180, Math.min(size.x, size.y) * 0.8);
    // Instant jump for a zoom change or a long pan — flyTo would zoom out, then in.
    // A short pan only when already close at the selected zoom.
    if (near) map.setView(dest, ZOOM_SELECTED, { animate: true, duration: NEAR_PAN_SECONDS });
    else map.setView(dest, ZOOM_SELECTED, { animate: false });
    showPins(true);
    requestAnimationFrame(() => showPins(true));
  }
  function restyle() {
    for (const b of bridges) {
      const m = markers[b.structure_number];
      if (m) m.setStyle(style(b));
    }
    if (halo) { layer.removeLayer(halo); halo = null; }
    if (selected && markers[selected]) {
      const ll = markers[selected].getLatLng();
      halo = L.circleMarker(ll, { radius: R_RING, color: '#0b3d6e', weight: 2, fill: false, interactive: false }).addTo(layer);
      markers[selected].bringToFront();
      markers[selected].openPopup();
    } else if (map) {
      map.closePopup();
    }
  }
  function redraw() {
    layer.clearLayers(); markers = {}; halo = null;
    for (const b of bridges) {
      if (visible && !visible.has(b.structure_number)) continue;
      if (b.lat == null || b.lon == null) continue;
      if (isSafety(b)) {
        const icon = L.divIcon({
          className: 'safety-pulse-icon',
          html: '<span class="safety-pulse"></span>',
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        });
        L.marker([b.lat, b.lon], { icon, interactive: false, keyboard: false, zIndexOffset: -200 }).addTo(layer);
      }
      const m = L.circleMarker([b.lat, b.lon], style(b)).addTo(layer);
      m.bindPopup(popupHtml(b), { autoPan: false, closeButton: false, offset: [0, -8], minWidth: 200, maxWidth: 280, className: 'bridge-popup' });
      if (b.structure_number !== selected) m.bindTooltip(`${b.bdept} · ${b.town}`);
      m.on('click', () => onSelect && onSelect(b.structure_number));
      markers[b.structure_number] = m;
    }
    restyle();
  }
  return {
    init(id, opts) {
      onSelect = opts.onSelect;
      map = L.map(id, {
        preferCanvas: true,
        markerZoomAnimation: false,
        zoomAnimation: true,
        fadeAnimation: true,
      }).setView([42.2, -71.8], 8);
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; OpenStreetMap' }).addTo(map);
      layer = L.layerGroup().addTo(map);
      map.on('zoomstart', hidePins);
      map.on('zoomend moveend', showPins);
      new ResizeObserver(() => map.invalidateSize()).observe(document.getElementById(id));
    },
    setBridges(list) { bridges = list; redraw(); },
    setVisible(set) {
      const same = visible && set.size === visible.size && [...set].every(k => visible.has(k));
      visible = set; if (!same) redraw();
    },
    select(sn) {
      selected = sn || null;
      if (!selected) { restyle(); this.fitVisible(); return; }
      const b = bridges.find(x => x.structure_number === sn);
      if (b && visible && !visible.has(sn)) { visible = null; redraw(); }
      else restyle();
      if (b && b.lat != null) goTo(b.lat, b.lon);
    },
    fitVisible() {
      const pts = Object.values(markers).map(m => m.getLatLng());
      if (!pts.length) return;
      if (!mapReady()) { pendingView = { type: 'fit' }; return; }
      map.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 12 });
    },
    invalidate() { if (map) { map.invalidateSize(); applyPending(); } },
    view() {
      const bd = map.getBounds();
      return { zoom: map.getZoom(), bounds: { south: bd.getSouth(), west: bd.getWest(), north: bd.getNorth(), east: bd.getEast() } };
    },
  };
})();
