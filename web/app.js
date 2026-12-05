// All external strings (OSM names, user notes) go through textContent, never innerHTML.
const $ = id => document.getElementById(id);
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const map = L.map("map", { preferCanvas: true });
const grid = L.layerGroup().addTo(map), zones = L.layerGroup().addTo(map), others = L.layerGroup().addTo(map);
const radarMarks = L.layerGroup().addTo(map);
const layers = L.layerGroup().addTo(map), marks = L.layerGroup().addTo(map);
const COLOURS = { higher: "#c0392b", medium: "#e08e0b", lower: "#4a7d4a" };
let area, clicked, pin, seq = 0, current, viewSeq = 0;
const MIN_ZOOM = 15;

async function api(path, options) {
  const r = await fetch("/api" + path, options);
  if (!r.ok) { const body = await r.json().catch(() => ({})); throw new Error(typeof body.detail === "string" ? body.detail : "Request failed (" + r.status + ")"); }
  return r.json();
}
function table(target, head, rows) {
  const t = el("table"), h = el("tr"); head.forEach(x => h.append(el("th", x))); t.append(h);
  rows.forEach(cells => { const tr = el("tr"); cells.forEach(c => tr.append(el("td", c))); t.append(tr); });
  target.replaceChildren(t);
}
function detail(target, title, f) {
  const list = el("ul");
  f.actions.forEach(a => { const li = el("li", a.action); li.append(el("div", "Evidence: " + a.evidence, "muted")); list.append(li); });
  const facts = `Elevation ${f.elevation_m} m · depression ${f.depression_m} m · relative height ${f.relief_m} m · upslope cells ${f.flow_cells} · mapped water ${f.drain_m == null ? "none" : f.drain_m + " m"}`;
  const points = f.points ? "Index " + f.score + " = " + Object.entries(f.points).map(([k, v]) => `${k.replace("_", " ")} ${v}`).join(" + ") : "No index: not part of the ranked industrial set";
  const box = el("div"); box.append(el("h2", title), el("div", points), el("div", facts, "muted"), f.actions.length ? list : el("p", "No terrain-based check triggered. This does not mean the site is safe."));
  target.append(box);
}
async function loadUser(mine) {
  const [sites, incidents] = await Promise.all([api(`/areas/${area}/sites`), api(`/areas/${area}/incidents`)]);
  if (mine !== seq) return;
  marks.clearLayers(); $("sites").replaceChildren();
  if (!sites.length) $("sites").textContent = "None added.";
  sites.forEach(s => { detail($("sites"), s.name, s); const b = el("button", "Where to divert water: " + s.name); b.type = "button"; b.onclick = () => { $("detail").replaceChildren(el("h2", s.name)); showDiversion($("detail"), s.lat, s.lon).catch(err => $("msg").textContent = err.message); map.setView([s.lat, s.lon], 16); $("detail").scrollIntoView(); }; $("sites").append(b); L.circleMarker([s.lat, s.lon], { color: "#5b2d8e", radius: 7 }).bindTooltip(el("span", s.name)).addTo(marks); });
  if (incidents.length) table($("incidents"), ["When", "What", "Depth cm", "Source"], incidents.map(i => [i.observed_at.replace("T", " "), i.kind, i.depth_cm ?? "–", i.source]));
  else $("incidents").textContent = "None logged.";
  incidents.forEach(i => L.circleMarker([i.lat, i.lon], { color: "#000", radius: 4 }).bindTooltip(el("span", i.kind)).addTo(marks));
}
async function loadRadar(mine) {
  const rows = await api(`/areas/${area}/radar`);
  if (mine !== seq) return;
  if (!rows.length) { $("radar").textContent = "Not processed."; return; }
  const none = el("option", "Choose a pass to map"); none.value = ""; $("pass").append(none);
  rows.forEach((r, i) => { const o = el("option", `${r.date} (${r.role})`); o.value = i; $("pass").append(o); });
  table($("radar"), ["Pass", "Rain 3 d before, mm", "Hectares", "vs chance"], rows.map(r => [r.date + (r.role === "event" ? "" : " dry"), r.rain_prior_3d_mm, r.hectares, r.lift ?? "–"]));
  $("pass").onchange = () => {
    radarMarks.clearLayers();
    const r = rows[$("pass").value];
    if (r) r.points.forEach(([lon, lat]) => L.circleMarker([lat, lon], { radius: 2, stroke: false, fillColor: "#d6006f", fillOpacity: 1, interactive: false }).addTo(radarMarks));
  };
}
// With the filter off, every mapped building in view is drawn in grey (zoomed in only).
async function refreshBuildings() {
  const mine = ++viewSeq;
  others.clearLayers(); $("viewNote").textContent = "";
  if (!current) return;
  if ($("industrialOnly").checked) { $("viewNote").textContent = "Showing industrial buildings; dashed purple = mapped industrial land."; return; }
  if (map.getZoom() < MIN_ZOOM) { $("viewNote").textContent = "Zoom in further to see all buildings."; return; }
  const b = map.getBounds();
  const data = await api(`/areas/${current.id}/buildings?south=${b.getSouth()}&west=${b.getWest()}&north=${b.getNorth()}&east=${b.getEast()}`);
  if (mine !== viewSeq) return;
  data.rings.forEach(g => L.polygon(g.map(p => [p[1], p[0]]), { color: "#777", weight: 1, fillOpacity: .15 }).on("click", ev => inspect(ev.latlng).catch(err => $("msg").textContent = err.message)).addTo(others));
  $("viewNote").textContent = `${data.total} mapped buildings in view${data.truncated ? ", showing the first " + data.rings.length + " (zoom in)" : ""}. Grey = no industrial tag found; click one for terrain facts.`;
}
async function inspect(at) {
  const mine = seq, f = await api(`/areas/${area}/point?lat=${at.lat}&lon=${at.lng}`);
  if (mine !== seq) return;
  $("detail").replaceChildren(); detail($("detail"), "Selected building (not ranked)", f); $("detail").scrollIntoView(); await showDiversion($("detail"), at.lat, at.lng);
}
map.on("moveend", () => refreshBuildings().catch(err => $("viewNote").textContent = err.message));
$("industrialOnly").onchange = () => { zones.clearLayers(); drawZones(); refreshBuildings().catch(err => $("viewNote").textContent = err.message); };
function drawZones() {
  if (current && $("industrialOnly").checked) current.industrial_areas.forEach(g => L.polygon(g.map(p => [p[1], p[0]]), { color: "#6a3fa0", weight: 1, dashArray: "5", fill: false, interactive: false }).addTo(zones));
}
const SHADES = ["#2f7d4a", "#e0a100", "#c0392b"];
// Sectors sit in their own pane under buildings, so building clicks keep working.
map.createPane("segments").style.zIndex = 350;
const segmentRenderer = L.canvas({ pane: "segments" });
let segmentData = [], adding = false;
const segmentTip = L.tooltip({ direction: "top", offset: [0, -8] });
const insideRing = (ring, lat, lng) => ring.reduce((inside, [y1, x1], i) => {
  const [y2, x2] = ring[(i + 1) % ring.length];
  return (y1 > lat) !== (y2 > lat) && lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1 ? !inside : inside;
}, false);
// Looked up from the pointer position: layers drawn above would swallow their own mouse events.
function hoverSegment(ev) {
  const { lat, lng } = ev.latlng;
  const s = !adding && map.hasLayer(grid) && segmentData.find(x => x.rings.some(r => insideRing(r, lat, lng)));
  if (!s) { segmentTip.remove(); return; }
  segmentTip.setLatLng(ev.latlng).setContent(tip(s, segmentData.length)).addTo(map);
}
map.on("mousemove click", hoverSegment);
map.on("mouseout", () => segmentTip.remove());
const segmentShade = (s, n) => s.depression_pct === 0 ? SHADES[0] : s.rank <= n / 3 ? SHADES[2] : s.rank <= 2 * n / 3 ? SHADES[1] : SHADES[0];
function tip(s, n) {
  const box = el("div");
  const b = x => x ? `${x.name} (${x.score})` : "none";
  [`${s.id}${s.approximate ? " (approximate area)" : ""}: rank ${s.rank} of ${n} by low-spot area`, `${s.depression_pct}% of area in terrain depressions`,
   `Highest ground ${s.highest_m} m · lowest ${s.lowest_m} m`, `${s.buildings} ranked industrial buildings`,
   `Highest index: ${b(s.highest_building)}`, `Lowest index: ${b(s.lowest_building)}`].forEach(t => box.append(el("div", t)));
  return box;
}
async function loadSegments(mine) {
  const { segments } = await api(`/areas/${area}/segments`);
  if (mine !== seq) return;
  segmentData = segments;
  const n = segments.length;
  if (!n) { $("segmentSummary").textContent = "No Gurugram sectors are mapped in this area."; return; }
  segments.forEach(s => {
    const style = { renderer: segmentRenderer, pane: "segments", fillColor: segmentShade(s, n), fillOpacity: .28, interactive: false };
    if (s.approximate) s.rings.forEach(r => L.polygon(r, { ...style, stroke: false }).addTo(grid));
    else L.polygon(s.rings.map(r => [r]), { ...style, color: "#444", weight: 1 }).addTo(grid);
  });
  const byRank = [...segments].sort((a, b) => a.rank - b.rank);
  const jump = (label, s) => { const btn = el("button", `${label}: ${s.id} (${s.depression_pct}% low spots)`); btn.type = "button"; btn.onclick = () => map.fitBounds(s.bounds); return btn; };
  const approx = segments.filter(s => s.approximate).length;
  $("segmentSummary").replaceChildren(jump("Highest", byRank[0]), jump("Lowest", byRank[n - 1]),
    el("div", `${n} sectors: ${n - approx} with OpenStreetMap outlines (black edge, not checked against official records), ${approx} approximate (no edge). Red, amber, green = top, middle, bottom third by share of terrain low spots. Not flood risk or observed flooding.`, "muted"));
}
// Press a button, click the map, fill in the form that opens there.
const BUTTONS = { siteForm: "addSite", incForm: "addObs" };
function setAdding(form) {
  adding = form; segmentTip.remove();
  Object.entries(BUTTONS).forEach(([f, b]) => $(b).setAttribute("aria-pressed", String(f === form)));
  map.getContainer().style.cursor = form ? "crosshair" : "";
  $("msg").textContent = form ? "Now click the location on the map." : "";
}
Object.entries(BUTTONS).forEach(([f, b]) => $(b).onclick = () => { map.closePopup(); setAdding(adding === f ? false : f); });
const formPopup = L.popup({ minWidth: 220 });
map.on("click", ev => {
  if (!adding) return;
  const form = $(adding);
  setAdding(false);
  clicked = ev.latlng;
  // Opened after the other click handlers, which may move the map.
  setTimeout(() => { formPopup.setLatLng(clicked).setContent(form).openOn(map); form.querySelector("input").focus(); }, 0);
});
map.on("popupclose", ev => { if (ev.popup === formPopup) Object.keys(BUTTONS).forEach(f => $("formStore").append($(f))); });
// Diversion suggestion for the selected place.
const route = L.layerGroup().addTo(map);
async function showDiversion(box, lat, lon) {
  const mine = seq, d = await api(`/areas/${area}/divert?lat=${lat}&lon=${lon}`);
  if (mine !== seq || !box.isConnected) return;
  route.clearLayers();
  const title = { gravity: "Possible gravity route (screening)", pumping: "Pumping likely needed (screening)", unknown: "No outlet known" }[d.method];
  const list = el("ul");
  d.steps.forEach(s => list.append(el("li", s)));
  box.append(el("h2", "Where to take the water: " + title), list,
    el("div", "Not a design. Do not send storm water into sewers. Straight line only; sewers, capacity and land access are not known. Have an engineer check it.", "muted"));
  if (d.to) L.polyline([[lat, lon], d.to], { color: "#d6006f", weight: 3, dashArray: "6" }).addTo(route);
}
// Sewer lines appear only if data/raw/sewers.geojson has been supplied.
const sewerLayer = L.layerGroup();
$("showSewers").onchange = async () => {
  sewerLayer.remove(); sewerLayer.clearLayers();
  if (!$("showSewers").checked) { $("msg").textContent = ""; return; }
  const data = await api("/sewers");
  if (!data.available) { $("showSewers").checked = false; $("msg").textContent = "No sewer line data loaded. Add data/raw/sewers.geojson (obtained with the owner's permission)."; return; }
  data.lines.forEach(l => L.polyline(l, { color: "#7a4a12", weight: 2, interactive: false }).addTo(sewerLayer));
  sewerLayer.addTo(map);
};
const pondLayer = L.layerGroup();
$("showPonds").onchange = () => $("showPonds").checked ? pondLayer.addTo(map) : pondLayer.remove();
$("showSegments").onchange = () => $("showSegments").checked ? grid.addTo(map) : grid.remove();
async function show(id) {
  setAdding(false); map.closePopup(); route.clearLayers(); pondLayer.clearLayers();
  const mine = ++seq; area = id; clicked = null; if (pin) pin.remove();
  ["coverage", "forecast", "facilities", "detail", "pass", "radar", "sites", "incidents", "history", "msg"].forEach(x => $(x).replaceChildren());
  layers.clearLayers(); marks.clearLayers(); radarMarks.clearLayers(); zones.clearLayers(); others.clearLayers(); grid.clearLayers(); segmentData = []; segmentTip.remove(); $("segmentSummary").replaceChildren(); current = null; viewSeq++;
  const d = await api("/areas/" + id);
  if (mine !== seq) return;
  current = d;
  const [s, w, n, e] = d.bbox; map.fitBounds([[s, w], [n, e]]);
  const flip = g => g.map(p => [p[1], p[0]]);
  const [cx, cy] = d.cell_deg;
  d.ponds.forEach(([lon, lat, depth]) => L.rectangle([[lat - cy / 2, lon - cx / 2], [lat + cy / 2, lon + cx / 2]], { stroke: false, fillColor: "#2471c8", fillOpacity: Math.min(.8, .25 + depth / 5), interactive: false }).addTo(pondLayer));
  d.roads.forEach(g => L.polyline(flip(g), { color: "#aaa", weight: 1, interactive: false }).addTo(layers));
  d.water.forEach(g => L.polyline(flip(g), { color: "#0b4f8a", weight: 2, interactive: false }).addTo(layers));
  L.rectangle([[s, w], [n, e]], { color: "#333", weight: 1, dashArray: "4", fill: false, interactive: false }).addTo(layers);
  const c = d.coverage;
  $("coverage").textContent = `Study box is an assumption, not an official boundary. ${c.industrial_buildings_scored} industrial buildings identified of ${c.osm_buildings} OpenStreetMap buildings fetched; many industrial units are likely missing. ${c.mapped_water_features} mapped water features. Blue = DEM depressions of ${d.min_depth_m} m or more (may be artefacts, ponds or excavations).${d.citywide ? " City view draws major roads only." : ""}`;
  const pick = f => { $("detail").replaceChildren(); detail($("detail"), f.name || "Unnamed building " + f.osm_id, f); map.setView([f.lat, f.lon], 17); showDiversion($("detail"), f.lat, f.lon).catch(err => $("msg").textContent = err.message); $("detail").scrollIntoView(); };
  d.facilities.forEach(f => L.polygon(flip(f.geometry), { color: COLOURS[f.band], weight: 2 }).on("click", () => pick(f)).addTo(layers));
  const head = el("tr"); ["Building", "Index", "Band"].forEach(x => head.append(el("th", x))); $("facilities").append(head);
  d.facilities.slice(0, 15).forEach(f => { const tr = el("tr", null, "pick"); tr.tabIndex = 0; [f.name || "Unnamed " + f.osm_id, f.score, f.band].forEach(x => tr.append(el("td", x))); tr.onclick = () => pick(f); tr.onkeydown = ev => { if (ev.key === "Enter") pick(f); }; $("facilities").append(tr); });
  if (!d.facilities.length) $("detail").textContent = "No industrial buildings are tagged in OpenStreetMap here. Add sites by clicking the map.";
  loadRadar(mine).catch(err => $("msg").textContent = err.message);
  drawZones();
  loadSegments(mine).catch(err => $("msg").textContent = err.message);
  refreshBuildings().catch(err => $("viewNote").textContent = err.message);
  const h = d.rain_history;
  table($("history"), ["Date", "mm/day", "IMD category"], h.top.map(r => [r.date, r.mm, r.category]));
  $("history").append(el("div", `${h.heavy_day_count} days of 64.5 mm or more, ${h.from} to ${h.to}. Open-Meteo reanalysis, not rain gauges; local extremes may be understated. Not a flood record.`, "muted"));
  loadUser(mine).catch(err => $("msg").textContent = err.message);
  try {
    const fc = await api(`/areas/${id}/forecast`);
    if (mine !== seq) return;
    table($("forecast"), ["Date", "Total mm", "Peak mm/h", "Watch"], fc.days.map(x => [x.date, x.total_mm ?? "–", x.peak_mm_h ?? "–", x.level]));
    $("forecast").append(el("div", `${fc.source}, retrieved ${fc.retrieved}${fc.stale ? " · REFRESH FAILED, showing old data" : ""}`, "muted"));
  } catch (err) { if (mine === seq) $("forecast").textContent = err.message; }
}
map.on("click", ev => { clicked = ev.latlng; if (pin) pin.remove(); pin = L.circleMarker(clicked, { color: "#000", radius: 8, fill: false }).addTo(map); });
function submit(form, path, body) {
  form.onsubmit = async ev => {
    ev.preventDefault();
    if (!clicked) return;
    const data = Object.fromEntries(new FormData(form));
    try {
      await api(`/areas/${area}/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...body(data), lat: clicked.lat, lon: clicked.lng }) });
      form.reset(); map.closePopup(); $("msg").textContent = "Saved."; await loadUser(seq);
    } catch (err) { $("msg").textContent = err.message; }
  };
}
submit($("siteForm"), "sites", d => d);
submit($("incForm"), "incidents", d => ({ ...d, depth_cm: d.depth_cm === "" ? null : Number(d.depth_cm) }));
(async () => {
  (await api("/areas")).forEach(a => { const o = el("option", a.name); o.value = a.id; $("area").append(o); });
  $("area").onchange = () => show($("area").value);
  await show($("area").value);
})().catch(err => $("msg").textContent = err.message);
