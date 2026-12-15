// Île-de-France rail pulse: replay of one day of trains + a few lenses on it.
// No build step, no framework: Leaflet for the base map, a canvas for trains.
"use strict";

const CHANGE = 180; // seconds needed to change trains in a station (same as Python)
const PMR_CHANGE = 300; // a wheelchair user needs more time to change (lifts), same as Python
const PMR_BLUE = "#69b7e8";
const state = { pmr: false, mode: "replay", day: "weekday", t: 8 * 3600, playing: true, speed: 120,
                families: new Set(["RER", "Transilien", "TER"]), origin: null, ea: null };
let NET, TRIPS = {}, CONN = {}, edgeLines = [], map, canvas, ctx, stationLayer, stationMarkers = [];

const $ = (id) => document.getElementById(id);
const clock = (s) => { s = ((s % 86400) + 86400) % 86400;
  return String(Math.floor(s / 3600)).padStart(2, "0") + ":" + String(Math.floor(s / 60) % 60).padStart(2, "0"); };

async function load() {
  const get = (f) => fetch("data/" + f).then((r) => r.json());
  [NET, TRIPS.weekday, TRIPS.sunday] = await Promise.all(
    [get("network.json"), get("trips_weekday.json"), get("trips_sunday.json")]);
  $("dates").textContent = `weekday ${NET.weekday}, Sunday ${NET.sunday}`;
  for (const d of ["weekday", "sunday"]) CONN[d] = buildConnections(TRIPS[d]);
  initMap();
  initUI();
  requestAnimationFrame(loop);
}

// ---------- geometry: follow the rebuilt track for express hops ----------
const hopCache = new Map();
function hopPath(a, b) {
  const key = a + "," + b;
  if (hopCache.has(key)) return hopCache.get(key);
  let ids = [a, ...(NET.via[key] || []), b];
  const pts = ids.map((i) => [NET.stations[i][1], NET.stations[i][2]]);
  const cum = [0];
  for (let i = 1; i < pts.length; i++)
    cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], (pts[i][1] - pts[i - 1][1]) * 0.66));
  const h = { pts, cum };
  hopCache.set(key, h);
  return h;
}
function along(h, f) {
  const target = f * h.cum[h.cum.length - 1];
  for (let i = 1; i < h.pts.length; i++) {
    if (target <= h.cum[i] || i === h.pts.length - 1) {
      const seg = h.cum[i] - h.cum[i - 1], g = seg ? (target - h.cum[i - 1]) / seg : 0;
      return [h.pts[i - 1][0] + (h.pts[i][0] - h.pts[i - 1][0]) * g,
              h.pts[i - 1][1] + (h.pts[i][1] - h.pts[i - 1][1]) * g];
    }
  }
  return h.pts[h.pts.length - 1];
}

// Trip = [routeIndex, [station, arr, dep, station, arr, dep, ...]]
function trainPositions(t) {
  const out = [];
  const trips = TRIPS[state.day];
  for (let idx = 0; idx < trips.length; idx++) {
    const [r, s, acc] = trips[idx];
    if (s[2] > t) break; // trips are sorted by first departure
    if (s[s.length - 2] < t) continue;
    const route = NET.routes[r];
    if (!state.families.has(route[2])) continue;
    for (let k = 0; k < s.length; k += 3) {
      if (s[k + 1] <= t && t <= s[k + 2]) { // dwelling
        out.push([NET.stations[s[k]][1], NET.stations[s[k]][2], route[1], acc, idx]); break; }
      if (k + 3 < s.length && s[k + 2] < t && t < s[k + 4]) { // moving
        const f = (t - s[k + 2]) / (s[k + 4] - s[k + 2]);
        const p = along(hopPath(s[k], s[k + 3]), f);
        out.push([p[0], p[1], route[1], acc, idx]); break; }
    }
  }
  return out;
}

// ---------- Connection Scan Algorithm (same logic as csa.py) ----------
function buildConnections(trips) {
  const list = [];
  trips.forEach(([r, s], trip) => {
    for (let k = 0; k + 3 < s.length; k += 3) list.push([s[k + 2], s[k + 4], s[k], s[k + 3], trip]);
  });
  list.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
  const n = list.length, c = { dt: new Int32Array(n), at: new Int32Array(n),
    ds: new Int32Array(n), as: new Int32Array(n), trip: new Int32Array(n), nTrips: trips.length };
  list.forEach((x, i) => { c.dt[i] = x[0]; c.at[i] = x[1]; c.ds[i] = x[2]; c.as[i] = x[3]; c.trip[i] = x[4]; });
  return c;
}
function footpaths() {
  if (!NET._foot) { NET._foot = NET.stations.map(() => []);
    for (const [a, b, s] of NET.transfers) NET._foot[a].push([b, s]); }
  return NET._foot;
}
// PMR: board and alight only at stations confirmed accessible, only on
// accessible trains, 5 min to change, no walking links (not known as step-free).
function earliestArrival(origin, t0, pmr = false) {
  const c = CONN[state.day], n = NET.stations.length, foot = pmr ? NET.stations.map(() => []) : footpaths();
  const trips = TRIPS[state.day], change = pmr ? PMR_CHANGE : CHANGE;
  const ok = (i) => !pmr || NET.stations[i][3] === 1;
  const ea = new Float64Array(n).fill(Infinity), ready = new Float64Array(n).fill(Infinity);
  const onBoard = new Uint8Array(c.nTrips);
  ea[origin] = t0;
  if (!ok(origin)) return ea;
  ready[origin] = t0;
  for (const [o, s] of foot[origin]) { ea[o] = Math.min(ea[o], t0 + s); ready[o] = Math.min(ready[o], t0 + s); }
  let lo = 0, hi = c.dt.length; while (lo < hi) { const m = (lo + hi) >> 1; if (c.dt[m] < t0) lo = m + 1; else hi = m; }
  for (let i = lo; i < c.dt.length; i++) {
    if (pmr && !trips[c.trip[i]][2]) continue;
    if (onBoard[c.trip[i]] || ready[c.ds[i]] <= c.dt[i]) {
      onBoard[c.trip[i]] = 1;
      const b = c.as[i], t = c.at[i];
      if (!ok(b)) continue; // the train goes through, but you cannot get off here
      if (t < ea[b]) {
        ea[b] = t; ready[b] = Math.min(ready[b], t + change);
        for (const [o, s] of foot[b]) if (t + s < ea[o]) { ea[o] = t + s; ready[o] = Math.min(ready[o], t + s + change); }
      }
    }
  }
  return ea;
}

// ---------- colour scales ----------
const RAMP = ["#fde3a7", "#fc8961", "#b73779", "#51127c", "#1d1147"]; // magma-like, light = close
function ramp(x, stops = RAMP) {
  x = Math.max(0, Math.min(1, x)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x)), f = x - i;
  const a = parseInt(stops[i].slice(1), 16), b = parseInt(stops[i + 1].slice(1), 16);
  const mix = (sh) => Math.round(((a >> sh) & 255) * (1 - f) + ((b >> sh) & 255) * f);
  return `rgb(${mix(16)},${mix(8)},${mix(0)})`;
}
const VIRIDIS = ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"];
const DIVERGE = ["#d73027", "#fc8d59", "#fee090", "#e0f3f8", "#4575b4"];


// ---------- town names in the background ----------
// [label, station used as anchor, rank]: rank 1 always shown, 2 from zoom 10, 3 from zoom 11
const TOWNS = [
  ["PARIS", "Châtelet - Les Halles", 1],
  ["Versailles", "Versailles Chantiers", 1], ["Meaux", "Meaux", 1], ["Melun", "Melun", 1],
  ["Pontoise", "Pontoise", 1], ["Mantes-la-Jolie", "Mantes-la-Jolie", 1], ["Évry", "Évry - Courcouronnes", 1],
  ["Cergy", "Cergy Préfecture", 3], ["Rambouillet", "Rambouillet", 1], ["Étampes", "Étampes", 1],
  ["Fontainebleau", "Fontainebleau - Avon", 1], ["Provins", "Provins", 1], ["Creil", "Creil", 1],
  ["Marne-la-Vallée", "Marne-la-Vallée - Chessy", 1], ["Saint-Germain-en-Laye", "Saint-Germain-en-Laye", 3],
  ["Poissy", "Poissy", 2], ["Coulommiers", "Coulommiers", 2], ["Corbeil-Essonnes", "Corbeil-Essonnes", 3],
  ["Massy", "Massy - Palaiseau", 3], ["Argenteuil", "Argenteuil", 3], ["Saint-Denis", "Saint-Denis", 3],
  ["Nanterre", "Nanterre - Préfecture", 3], ["Juvisy", "Juvisy", 3], ["Roissy (CDG)", "Aéroport CDG 1 (Terminal 3)", 2],
  ["Saint-Quentin-en-Yvelines", "Saint-Quentin en Yvelines - Montigny-le-Bretonneux", 3], ["Dourdan", "Dourdan", 2],
  ["Montereau", "Montereau", 2], ["Nemours", "Nemours - Saint-Pierre", 2], ["Persan", "Persan - Beaumont", 2],
  ["Conflans", "Conflans-Sainte-Honorine", 3], ["Chelles", "Chelles - Gournay", 2], ["Mitry-Mory", "Mitry - Claye", 2],
  ["Brétigny", "Brétigny", 3], ["Tournan", "Tournan", 2], ["La Défense", "La Défense", 3],
  ["Dreux", "Dreux", 2], ["Château-Thierry", "Château-Thierry", 2], ["Crépy-en-Valois", "Crépy-en-Valois", 2],
  ["Gisors", "Gisors", 2], ["Vernon", "Vernon - Giverny", 2], ["Malesherbes", "Malesherbes", 2],
  ["Montargis", "Montargis", 2], ["Chartres", "Chartres", 2], ["Sens", "Sens", 2], ["Beauvais", "Beauvais", 2],
  ["Ermont", "Ermont - Eaubonne", 3], ["Sarcelles", "Sarcelles - Saint-Brice", 3], ["Torcy", "Torcy", 3],
  ["Noisy-le-Grand", "Noisy-le-Grand - Mont d'Est", 3], ["Vincennes", "Vincennes", 3], ["Sartrouville", "Sartrouville", 3],
  ["Houilles", "Houilles - Carrières-sur-Seine", 3], ["Boissy-Saint-Léger", "Boissy-Saint-Léger", 3],
  ["Villiers-le-Bel", "Villiers-le-Bel - Gonesse - Arnouville", 3], ["Orly", "Orly Ville", 3],
  ["Noisy-le-Sec", "Noisy-le-Sec", 3], ["Le Raincy", "Le Raincy - Villemomble - Montfermeil", 3],
];
function addTownLabels() {
  // PARIS is a big faded watermark under the lines (a Leaflet pane);
  // the other names are drawn on the train canvas, on top, so trains never hide them.
  map.createPane("paris").style.zIndex = 350;
  const byName = new Map(NET.stations.map((s) => [s[0], s]));
  state.towns = TOWNS.map(([label, anchor, rank]) => {
    const s = byName.get(anchor);
    return s ? { label, rank, lat: s[1], lon: s[2] } : null;
  }).filter(Boolean);
  const paris = state.towns.find((t) => t.label === "PARIS");
  L.marker([paris.lat, paris.lon], { pane: "paris", interactive: false, keyboard: false,
    icon: L.divIcon({ className: "town paris", html: "<span>PARIS</span>", iconSize: null }) }).addTo(map);
}
function drawTownLabels() {
  const z = map.getZoom();
  ctx.save();
  ctx.lineJoin = "round"; ctx.textBaseline = "bottom";
  for (const t of state.towns) {
    if (t.label === "PARIS" || (t.rank === 2 && z < 10) || (t.rank === 3 && z < 11)) continue;
    const p = map.latLngToContainerPoint([t.lat, t.lon]);
    const big = t.rank === 1;
    ctx.font = big ? '700 13px "Helvetica Neue", Arial, sans-serif' : '600 12px "Helvetica Neue", Arial, sans-serif';
    const text = big ? t.label.toUpperCase() : t.label;
    ctx.lineWidth = 4; ctx.strokeStyle = "rgba(255,255,255,0.95)"; ctx.strokeText(text, p.x + 8, p.y - 6);
    ctx.fillStyle = "#46505b"; ctx.fillText(text, p.x + 8, p.y - 6);
  }
  ctx.restore();
}

// ---------- map ----------
function initMap() {
  map = L.map("map", { zoomControl: false, preferCanvas: true }).setView([48.86, 2.35], 10);
  L.control.zoom({ position: "bottomright" }).addTo(map);
  // Free OpenStreetMap tiles (no key), greyed in CSS so the coloured lines stand out
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors | timetable &copy; IDFM (ODbL)',
    maxZoom: 17 }).addTo(map);
  for (const [a, b, color] of NET.edges)
    edgeLines.push(L.polyline([NET.stations[a].slice(1, 3), NET.stations[b].slice(1, 3)],
               { color, weight: 3, opacity: 0.9, interactive: false }).addTo(map));
  addTownLabels();
  stationLayer = L.layerGroup().addTo(map);
  map.on("click", pickTrain);
  NET.stations.forEach(([name, lat, lon], i) => {
    const m = L.circleMarker([lat, lon], { radius: 2, weight: 1, color: "#46505b", fillColor: "#fff", fillOpacity: 1 })
      .bindTooltip(name).on("click", () => pickOrigin(i));
    m.addTo(stationLayer);
    stationMarkers.push(m);
  });
  canvas = document.createElement("canvas");
  canvas.style.cssText = "position:absolute;inset:0;pointer-events:none;z-index:450";
  $("map").appendChild(canvas);
  ctx = canvas.getContext("2d");
  const resize = () => { const r = window.devicePixelRatio || 1;
    canvas.width = innerWidth * r; canvas.height = innerHeight * r;
    canvas.style.width = innerWidth + "px"; canvas.style.height = innerHeight + "px"; ctx.setTransform(r, 0, 0, r, 0, 0); };
  addEventListener("resize", resize); resize();
}

function drawTrains() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (state.mode !== "replay") { $("count").textContent = ""; drawTownLabels(); return; }
  const pos = trainPositions(state.t);
  const radius = map.getZoom() >= 12 ? 5 : 4;
  let accessible = 0;
  state.lastPos = [];
  let chosen = null;
  for (const [lat, lon, color, acc, idx] of pos) {
    const p = map.latLngToContainerPoint([lat, lon]);
    state.lastPos.push([p.x, p.y, idx]);
    if (state.selected && state.selected.day === state.day && state.selected.idx === idx) chosen = p;
    ctx.beginPath(); ctx.arc(p.x, p.y, radius + 1.5, 0, 6.2832);
    accessible += acc;
    ctx.fillStyle = "#fff"; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = "#1f262f"; ctx.stroke();
    if (state.pmr && !acc) continue; // not wheelchair accessible: hollow
    ctx.beginPath(); ctx.arc(p.x, p.y, radius, 0, 6.2832);
    ctx.fillStyle = color; ctx.fill();
  }
  drawTownLabels();
  if (chosen) { // selected train: a slate ring that follows it
    ctx.beginPath(); ctx.arc(chosen.x, chosen.y, radius + 7, 0, 6.2832);
    ctx.lineWidth = 3; ctx.strokeStyle = "#46505b"; ctx.stroke();
  }
  $("count").textContent = state.pmr ? `${accessible} of ${pos.length} trains accessible` : `${pos.length} trains`;
  if (state.selected) updateTrainCard();
}

// ---------- click on a train: its departure, arrival and next stop ----------
let tripLine = null;
function pickTrain(e) {
  if (state.mode !== "replay" || !state.lastPos) return;
  const c = map.latLngToContainerPoint(e.latlng);
  let best = null, bestD = 14; // pixels
  for (const [x, y, idx] of state.lastPos) {
    const d = Math.hypot(x - c.x, y - c.y);
    if (d < bestD) { bestD = d; best = idx; }
  }
  if (best === null) return;
  state.selected = { day: state.day, idx: best };
  const s = TRIPS[state.day][best][1], pts = [];
  for (let k = 0; k + 3 < s.length; k += 3) for (const p of hopPath(s[k], s[k + 3]).pts) pts.push(p);
  if (tripLine) tripLine.remove();
  tripLine = L.polyline(pts, { color: "#46505b", weight: 7, opacity: 0.35, interactive: false }).addTo(map);
  updateTrainCard();
}
function closeTrain() {
  state.selected = null;
  if (tripLine) { tripLine.remove(); tripLine = null; }
  $("train").hidden = true;
}
function updateTrainCard() {
  const sel = state.selected;
  if (!sel || sel.day !== state.day) { closeTrain(); return; }
  const [r, s, acc] = TRIPS[sel.day][sel.idx];
  const [line, color, family, longName] = NET.routes[r];
  const name = (k) => NET.stations[s[k]][0];
  const first = 0, last = s.length - 3, t = state.t;
  let status;
  if (t < s[first + 2]) status = `Leaves in ${Math.ceil((s[first + 2] - t) / 60)} min`;
  else if (t >= s[last + 1]) status = "Arrived";
  else {
    let k = 0;
    while (k < last && s[k + 2] < t) k += 3; // next stop (or current one while dwelling)
    status = s[k + 1] <= t ? `At ${name(k)}` : `Next stop: ${name(k)} at ${clock(s[k + 1])}`;
  }
  const badge = `<span class="line-badge" style="background:${color}">${line === "TER" ? "TER" : line}</span>`;
  $("train").hidden = false;
  $("train").innerHTML = `
    <button class="close" aria-label="Close">&times;</button>
    <div class="train-head">${badge}<span>${family} to <b>${name(last)}</b></span></div>
    <table>
      <tr><td>Departure</td><td><b>${clock(s[first + 2])}</b></td><td>${name(first)}</td></tr>
      <tr><td>Arrival</td><td><b>${clock(s[last + 1])}</b></td><td>${name(last)}</td></tr>
    </table>
    <div class="train-status">${status}</div>
    <div class="train-meta">${s.length / 3} stops, ${Math.round((s[last + 1] - s[first + 2]) / 60)} min${acc ? " &middot; <span class=\"pmr-tag\">&#9855; accessible</span>" : " &middot; not flagged as wheelchair accessible"}</div>`;
  $("train").querySelector(".close").onclick = closeTrain;
}

// ---------- modes ----------
const HINTS = {
  replay: "Each dot is a train, coloured by its line. Click a train to see where it goes and when it arrives. Turn on PMR to see what is usable in a wheelchair.",
  iso: "Click any station: colours show the earliest arrival everywhere, leaving at the slider time (Connection Scan Algorithm, 3 min to change trains, 5 min in PMR mode).",
  access: "How many stations you can reach within 45 min of leaving at 08:00 on a weekday. Bigger and brighter = better connected.",
  sunday: "Trains on Sunday as a share of weekday trains, per station. Red = the station loses most of its service.",
};
function setMode(mode) {
  state.mode = mode;
  document.querySelectorAll("#modes button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  if (mode !== "replay") closeTrain();
  $("hint").textContent = HINTS[mode];
  // lines in full colour for the replay, faded behind the analysis views
  edgeLines.forEach((l) => l.setStyle({ opacity: mode === "replay" ? 0.9 : 0.3 }));
  if (mode === "iso" && state.playing) $("play").click(); // freeze time while exploring
  if (mode === "iso" && state.origin === null) pickOrigin(NET.stations.findIndex((s) => s[0].startsWith("Châtelet")));
  else paintStations();
}
function pickOrigin(i) {
  if (state.mode !== "iso") return;
  state.origin = i;
  state.ea = earliestArrival(i, state.t, state.pmr);
  state.eaT = state.t;
  paintStations();
}
function paintStations() {
  const legend = $("legend");
  stationMarkers.forEach((m, i) => {
    let color = "#fff", r = 2, op = 1;
    if (state.pmr && state.mode === "replay") {
      color = NET.stations[i][3] === 1 ? PMR_BLUE : "#fff"; r = NET.stations[i][3] === 1 ? 4 : 2.5;
    }
    if (state.mode === "iso" && state.pmr && NET.stations[state.origin][3] !== 1) {
      color = NET.stations[i][3] === 1 ? PMR_BLUE : "#fff"; r = NET.stations[i][3] === 1 ? 4 : 2;
      if (i === state.origin) { color = "#e9e9e9"; r = 8; }
    } else if (state.mode === "iso" && state.ea) {
      const mins = (state.ea[i] - state.eaT) / 60;
      color = isFinite(mins) ? ramp(mins / 120) : "#e9e9e9"; r = i === state.origin ? 8 : isFinite(mins) ? 4.5 : 2.5; op = 1;
    } else if (state.mode === "access") {
      const a = state.pmr ? NET.access45_pmr : NET.access45;
      const v = a[i] / Math.max(...NET.access45);
      color = ramp(v, VIRIDIS); r = 3 + v * 7; op = 0.95;
    } else if (state.mode === "sunday") {
      const w = NET.dep_weekday[i], s = NET.dep_sunday[i];
      color = w ? ramp((s / w - 0.2) / 1.0, DIVERGE) : "#e9e9e9"; r = 2.5 + Math.sqrt(w) / 4; op = 0.95;
      m.setTooltipContent(`${NET.stations[i][0]}: ${s} trains on Sunday vs ${w} on a weekday`);
    }
    if (state.mode !== "sunday") m.setTooltipContent(state.mode === "iso" && state.ea && isFinite(state.ea[i])
      ? `${NET.stations[i][0]}: ${Math.round((state.ea[i] - state.eaT) / 60)} min (arrive ${clock(state.ea[i])})`
      : state.mode === "access" ? `${NET.stations[i][0]}: ${(state.pmr ? NET.access45_pmr : NET.access45)[i]} stations in 45 min${state.pmr ? " in a wheelchair" : ""}`
      : NET.stations[i][0] + (state.pmr ? (NET.stations[i][3] === 1 ? " (accessible)" : " (accessibility not confirmed in the data)") : ""));
    m.setStyle({ fillColor: color, fillOpacity: op }); m.setRadius(r);
  });
  const bar = (stops, left, right) => `<div class="bar" style="background:linear-gradient(90deg,${stops.join(",")})"></div><div class="ends"><span>${left}</span><span>${right}</span></div>`;
  const pmrNote = state.pmr ? ` <span class="pmr-tag">&#9855; wheelchair</span>` : "";
  const isoInfo = () => {
    const reached = Array.from(state.ea).filter((t) => t <= state.eaT + 45 * 60).length;
    if (state.pmr && NET.stations[state.origin][3] !== 1)
      return `<b>${NET.stations[state.origin][0]}</b> is not confirmed as accessible in the open data, so no accessible journey starts here. Pick a blue station.`;
    return `From <b>${NET.stations[state.origin][0]}</b> at ${clock(state.eaT)}${pmrNote}: ${reached} stations within 45 min` + bar(RAMP, "0 min", "120 min");
  };
  legend.innerHTML = state.mode === "iso" ? isoInfo()
    : state.mode === "access" ? (state.pmr ? "Wheelchair users, leaving at 08:00" + pmrNote : "") + bar(VIRIDIS, "few stations", `${Math.max(...NET.access45)} stations`)
    : state.mode === "sunday" ? bar(DIVERGE, "20% of weekday", "120%")
    : state.pmr ? `<span class="dot" style="background:${PMR_BLUE}"></span> station accessible &nbsp; <span class="dot ring"></span> not confirmed<br>Hollow trains are not wheelchair accessible.` : "";
}

// ---------- pulse chart ----------
function drawPulse() {
  const c = $("pulse"), g = c.getContext("2d"), r = devicePixelRatio || 1;
  c.width = c.clientWidth * r; c.height = c.clientHeight * r; g.setTransform(r, 0, 0, r, 0, 0);
  const W = c.clientWidth, H = c.clientHeight, run = NET.running, n = run.minute.length;
  const fams = ["RER", "Transilien", "TER"], suffix = state.day === "sunday" ? "_sunday" : "";
  const total = run.minute.map((_, i) => fams.reduce((a, f) => a + (state.families.has(f) && run[f + suffix] ? run[f + suffix][i] : 0), 0));
  const max = Math.max(...run.minute.map((_, i) => fams.reduce((a, f) => a + (run[f] ? run[f][i] : 0), 0))) || 1;
  const x = (m) => ((m - run.minute[0]) / (run.minute[n - 1] - run.minute[0])) * W;
  g.clearRect(0, 0, W, H);
  g.beginPath(); g.moveTo(0, H);
  total.forEach((v, i) => g.lineTo(x(run.minute[i]), H - (v / max) * (H - 6)));
  g.lineTo(W, H); g.fillStyle = "#8d97a3"; g.fill();
  g.strokeStyle = "#e2231a"; g.lineWidth = 1.5; g.beginPath(); g.moveTo(x(state.t / 60), 0); g.lineTo(x(state.t / 60), H); g.stroke();
  g.fillStyle = "#46505b"; g.font = "10px system-ui"; g.fillText("trains running, whole day", 4, 10);
}

// ---------- UI + loop ----------
function initUI() {
  document.querySelectorAll("#modes button").forEach((b) => b.onclick = () => setMode(b.dataset.mode));
  $("play").onclick = () => { state.playing = !state.playing; $("play").textContent = state.playing ? "Pause" : "Play"; };
  $("speed").onchange = (e) => state.speed = +e.target.value;
  $("day").onchange = (e) => { state.day = e.target.value; closeTrain(); if (state.origin !== null && state.mode === "iso") pickOrigin(state.origin); drawPulse(); };
  $("time").oninput = (e) => { state.t = +e.target.value; if (state.mode === "iso" && state.origin !== null) pickOrigin(state.origin); };
  $("pmr").onclick = () => {
    state.pmr = !state.pmr;
    $("pmr").classList.toggle("on", state.pmr);
    $("pmr").setAttribute("aria-pressed", state.pmr);
    if (state.mode === "iso" && state.origin !== null) pickOrigin(state.origin); else paintStations();
  };
  document.querySelectorAll("#families input").forEach((cb) => cb.onchange = () => {
    cb.checked ? state.families.add(cb.value) : state.families.delete(cb.value); drawPulse(); });
  // shareable links: index.html#mode=iso&t=08:00
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("pmr") === "1") $("pmr").click();
  if (h.get("t")) { const [hh, mm] = h.get("t").split(":").map(Number); state.t = hh * 3600 + mm * 60; $("time").value = state.t; }
  setMode(HINTS[h.get("mode")] ? h.get("mode") : "replay");
  drawPulse();
}
let last = performance.now(), lastPulse = 0;
function loop(now) {
  const dt = (now - last) / 1000; last = now;
  if (state.playing && state.mode !== "access" && state.mode !== "sunday") {
    state.t += dt * state.speed;
    if (state.t > +$("time").max) state.t = +$("time").min;
    $("time").value = state.t;
  }
  $("clock").textContent = clock(state.t);
  drawTrains();
  if (now - lastPulse > 500) { drawPulse(); lastPulse = now; }
  requestAnimationFrame(loop);
}
load().catch((e) => {
  $("hint").textContent = "Could not load the timetable data (" + e.message + "). If you opened the file directly, serve the folder instead: python -m http.server -d web";
});
