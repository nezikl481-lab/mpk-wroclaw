"use strict";

const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const RYNEK = [51.1100, 17.0320];
const REFRESH_MS = 30_000;

async function api(path) {
  const res = await fetch(path);
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.detail || `Błąd ${res.status}`);
  return data;
}

/* ---------- map ---------- */
const map = L.map("map", { zoomControl: true }).setView(RYNEK, 15);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
}).addTo(map);
const stopLayer = L.layerGroup().addTo(map);
const dotIcon = L.divIcon({ className: "", html: '<div class="stop-dot"></div>', iconSize: [12, 12] });

function showStopsOnMap(stops) {
  stopLayer.clearLayers();
  for (const s of stops) {
    L.marker([s.lat, s.lon], { icon: dotIcon, title: s.name })
      .on("click", () => openStop(s.name, s.id))
      .bindTooltip(`${esc(s.name)}${s.code ? ` (${esc(s.code)})` : ""}`)
      .addTo(stopLayer);
  }
}

// load stops around the map centre when the user stops moving the map
let moveTimer;
map.on("moveend", () => {
  clearTimeout(moveTimer);
  moveTimer = setTimeout(async () => {
    if (map.getZoom() < 15) { stopLayer.clearLayers(); return; } // too many stops when zoomed out
    const c = map.getCenter();
    try { showStopsOnMap(await api(`/api/stops/nearby?lat=${c.lat}&lon=${c.lng}&radius=1200`)); } catch { /* db missing */ }
  }, 250);
});

/* ---------- departures board ---------- */
let refreshTimer = null;
let current = null; // { name, postId }

async function openStop(name, postId = null) {
  current = { name, postId };
  clearInterval(refreshTimer);
  await renderBoard(true);
  refreshTimer = setInterval(() => renderBoard(false), REFRESH_MS);
}

async function renderBoard(moveMap) {
  const { name, postId } = current;
  const board = $("#board");
  if (moveMap) board.innerHTML = `<h2>${esc(name)}</h2><p class="muted">Ładuję odjazdy…</p>`;
  try {
    const params = new URLSearchParams({ name, limit: 20 });
    const data = await api(`/api/departures?${params}`);
    const posts = data.posts;
    let deps = data.departures;
    if (postId) deps = deps.filter(d => d.stop_id === postId);

    if (moveMap && posts.length) {
      map.setView([posts[0].lat, posts[0].lon], Math.max(map.getZoom(), 16));
    }

    board.innerHTML = `
      <h2>${esc(name)}</h2>
      ${posts.length > 1 ? `<div class="posts" aria-label="Słupki przystankowe">
        <button type="button" data-post="" aria-pressed="${!postId}">Wszystkie</button>
        ${posts.map(p => `<button type="button" data-post="${esc(p.id)}" aria-pressed="${p.id === postId}">${esc(p.code || p.id)}</button>`).join("")}
      </div>` : ""}
      ${deps.length ? `<ul class="deps">${deps.map(d => `
        <li>
          <span class="line ${d.type}">${esc(d.line)}</span>
          <span class="dir">${esc(d.direction)}</span>
          <span class="when ${d.in_min <= 3 ? "soon" : ""}">${d.in_min === 0 ? "teraz" : d.in_min < 60 ? `${d.in_min} min` : d.time}<small>${d.time}</small></span>
        </li>`).join("")}</ul>`
        : `<p class="muted">Brak odjazdów w ciągu najbliższych 2 godzin.</p>`}
      ${data.stale ? `<p class="stale">Rozkład w bazie jest nieaktualny. Pokazujemy typowy kurs na ten dzień tygodnia (wg rozkładu z ${new Date(`${data.timetable_day}T12:00`).toLocaleDateString("pl-PL")}).</p>` : ""}
      <p class="updated muted">Według rozkładu · odświeżono ${new Date().toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit" })}</p>`;
  } catch (e) {
    board.innerHTML = `<h2>${esc(name)}</h2><p class="error">${esc(e.message)}</p>`;
  }
}

$("#board").addEventListener("click", e => {
  const b = e.target.closest("[data-post]");
  if (b) { current.postId = b.dataset.post || null; renderBoard(false); }
  const near = e.target.closest("[data-name]");
  if (near) openStop(near.dataset.name);
});

/* ---------- search with suggestions ---------- */
const input = $("#q"), list = $("#suggest");
let suggestTimer, items = [], active = -1;

function closeSuggest() { list.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; }

function renderSuggest() {
  list.innerHTML = items.map((s, i) =>
    `<li role="option" id="opt${i}" aria-selected="${i === active}" data-i="${i}">${esc(s.name)} <small>${s.posts} ${s.posts === 1 ? "słupek" : "słupki"}</small></li>`).join("");
  list.hidden = !items.length;
  input.setAttribute("aria-expanded", String(!!items.length));
  input.setAttribute("aria-activedescendant", active >= 0 ? `opt${active}` : "");
}

function choose(i) {
  const s = items[i];
  if (!s) return;
  input.value = s.name;
  closeSuggest();
  openStop(s.name);
}

input.addEventListener("input", () => {
  clearTimeout(suggestTimer);
  const q = input.value.trim();
  if (q.length < 2) { items = []; renderSuggest(); return; }
  suggestTimer = setTimeout(async () => {
    try { items = await api(`/api/stops?q=${encodeURIComponent(q)}`); active = -1; renderSuggest(); }
    catch (e) { items = []; renderSuggest(); $("#board").innerHTML = `<p class="error">${esc(e.message)}</p>`; }
  }, 200);
});

// keyboard: arrows to move, Enter to choose, Escape to close
input.addEventListener("keydown", e => {
  if (list.hidden) return;
  if (e.key === "ArrowDown") { active = Math.min(active + 1, items.length - 1); renderSuggest(); e.preventDefault(); }
  if (e.key === "ArrowUp") { active = Math.max(active - 1, 0); renderSuggest(); e.preventDefault(); }
  if (e.key === "Enter") { choose(active >= 0 ? active : 0); e.preventDefault(); }
  if (e.key === "Escape") closeSuggest();
});
list.addEventListener("mousedown", e => { const li = e.target.closest("li"); if (li) choose(Number(li.dataset.i)); });
input.addEventListener("blur", () => setTimeout(closeSuggest, 150));

/* ---------- near me ---------- */
$("#nearBtn").addEventListener("click", () => {
  if (!navigator.geolocation) { alert("Przeglądarka nie obsługuje lokalizacji."); return; }
  navigator.geolocation.getCurrentPosition(async pos => {
    const { latitude: lat, longitude: lon } = pos.coords;
    map.setView([lat, lon], 16);
    L.circleMarker([lat, lon], { radius: 8, color: "#0b5db7", fillOpacity: .6 }).addTo(map);
    try {
      const stops = await api(`/api/stops/nearby?lat=${lat}&lon=${lon}&radius=800`);
      clearInterval(refreshTimer);
      // several posts share one name: show each name once, with the closest distance
      const byName = new Map();
      for (const s of stops) if (!byName.has(s.name)) byName.set(s.name, s);
      $("#board").innerHTML = `<h2>W pobliżu</h2>${byName.size
        ? `<ul class="nearby">${[...byName.values()].map(s => `<li data-name="${esc(s.name)}"><b>${esc(s.name)}</b><span class="muted">${s.distance_m} m</span></li>`).join("")}</ul>`
        : `<p class="muted">Brak przystanków w promieniu 800 m.</p>`}`;
    } catch (e) {
      $("#board").innerHTML = `<p class="error">${esc(e.message)}</p>`;
    }
  }, () => alert("Nie udało się ustalić lokalizacji."), { enableHighAccuracy: true, timeout: 10000 });
});

/* ---------- start ---------- */
api("/api/meta")
  .then(m => { $("#meta").textContent = `${m.stops} słupków · ${m.lines} linii · rozkład ważny ${m.valid_from ?? "?"} – ${m.valid_until ?? "?"}${m.expired ? " (nieaktualny)" : ""}`; map.fire("moveend"); })
  .catch(e => { $("#board").innerHTML = `<h2>Brak danych</h2><p class="error">${esc(e.message)}</p>`; });
