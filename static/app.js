const $ = (id) => document.getElementById(id);
const map = L.map("map").setView([43.655, -79.39], 13);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
const [track, cars, pins, runners] = [0, 0, 0, 0].map(() => L.layerGroup().addTo(map));
const RED = "#b3121d", BLUE = "#0b5fa5";
let mode = "trip", directions = [], frame = 0, shareText = "", liveRoutes = [], attempt = 0;
const ends = { from: null, to: null };

// ---------- small helpers ----------
const get = async (url, body) => {
  const reply = await fetch(url, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || "Something went wrong.");
  return data;
};
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const words = (s) => (s < 60 ? `${s} sec` : `${Math.round(s / 60)} min`);
const el = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
const fill = (select, items, pick = 0) => {
  select.replaceChildren(...items.map(([value, text]) => new Option(text, value)));
  select.selectedIndex = pick;
};
const hint = (text) => { $("hint").textContent = text; };

function reset() {
  attempt++;
  cancelAnimationFrame(frame);
  runners.clearLayers();
  if (mode === "trip") track.clearLayers();
  $("result").hidden = $("clock").hidden = true;
}

function setMode(next) {
  mode = next;
  reset();
  [track, pins, cars].forEach((layer) => layer.clearLayers());
  $("tabTrip").setAttribute("aria-pressed", mode === "trip");
  $("tabStops").setAttribute("aria-pressed", mode === "stops");
  $("tripForm").hidden = mode !== "trip";
  $("stopForm").hidden = mode !== "stops";
  liveRoutes = mode === "stops" ? [$("route").value] : [];
  if (mode === "stops" && directions.length) draw();
  if (mode === "trip") drawPins();
  showCars();
}

// ---------- live vehicles ----------
async function showCars() {
  const routes = liveRoutes;
  if (!routes.length) return cars.clearLayers();
  try {
    const { vehicles } = await get(`/api/vehicles?${routes.map((r) => `route=${encodeURIComponent(r)}`).join("&")}`);
    if (routes !== liveRoutes) return;
    cars.clearLayers();
    vehicles.forEach((v) => L.circleMarker([v.lat, v.lon],
      { radius: 7, color: "#fff", weight: 2, fillColor: RED, fillOpacity: 1 })
      .bindTooltip(el("span", `Vehicle ${v.id}`)).addTo(cars));
  } catch { /* the race still works without the dots */ }
}

// ---------- my trip ----------
function drawPins() {
  pins.clearLayers();
  for (const [key, letter] of [["from", "A"], ["to", "B"]]) {
    if (!ends[key]) continue;
    const icon = L.divIcon({ html: letter, className: "runner h", iconSize: [32, 32] });
    L.marker([ends[key].lat, ends[key].lon], { icon, draggable: true, title: key === "from" ? "Start" : "Finish" })
      .on("dragend", (e) => setEnd(key, { ...point(e.target.getLatLng()), name: "Pin on the map" }, false))
      .addTo(pins);
  }
}
const point = ({ lat, lng }) => ({ lat, lon: lng });

function setEnd(key, place, move = true) {
  ends[key] = place;
  $(`${key}Text`).value = place.name;
  $(`${key}Matches`).replaceChildren();
  reset();
  drawPins();
  if (!move) return;
  if (ends.from && ends.to) map.fitBounds([ends.from, ends.to].map((p) => [p.lat, p.lon]), { padding: [70, 70], maxZoom: 16 });
  else map.setView([place.lat, place.lon], 15);
}

function showMatches(key, found) {
  $(`${key}Matches`).replaceChildren(...found.map((p) => {
    const b = el("button", p.name);
    b.type = "button";
    b.append(el("small", p.detail));
    b.addEventListener("click", () => { setEnd(key, p); hint(""); });
    return b;
  }));
}

// typing: suggestions while you type. Otherwise a full search, on Enter or Race.
async function search(key, typing = false) {
  const text = $(`${key}Text`).value.trim(), { lat, lng } = map.getCenter();
  const stale = () => ends[key] || text !== $(`${key}Text`).value.trim();
  if (!text) return;
  if (!typing) hint("Searching...");
  try {
    const found = await get(`/api/search?q=${encodeURIComponent(text)}&lat=${lat.toFixed(2)}&lon=${lng.toFixed(2)}${typing ? "&typing" : ""}`);
    if (stale()) return;
    if (typing) { if (found.length) showMatches(key, found); return; }
    if (!found.length) return hint(`Nothing in Toronto matched "${text}". Try a street address, or click the map.`);
    if (found.length === 1 && found[0].sure) { setEnd(key, found[0]); return hint(""); }
    hint(found.length === 1 ? "Is this the one?" : "Choose the right match.");
    showMatches(key, found);
  } catch (err) { if (!typing && !stale()) hint(err.message); }
}

const timers = {};
for (const key of ["from", "to"]) {
  $(`${key}Text`).addEventListener("input", () => {
    ends[key] = null;
    $(`${key}Matches`).replaceChildren();
    reset();
    drawPins();
    hint("");
    clearTimeout(timers[key]);
    if ($(`${key}Text`).value.trim().length >= 2) timers[key] = setTimeout(() => search(key, true), 150);
  });
  $(`${key}Text`).addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); clearTimeout(timers[key]); search(key); }
  });
}
map.on("click", (e) => {
  if (mode !== "trip") return;
  setEnd(ends.from ? "to" : "from", { ...point(e.latlng), name: "Pin on the map" }, false);
});
$("locate").addEventListener("click", () => {
  if (!navigator.geolocation) return hint("This browser can't share a location. Click the map instead.");
  hint("Finding you...");
  navigator.geolocation.getCurrentPosition(({ coords }) => {
    setEnd("from", { lat: coords.latitude, lon: coords.longitude, name: "My location" });
    hint(`Accurate to about ${Math.round(coords.accuracy)} m. Drag pin A if it's off.`);
  }, () => hint("Couldn't get your location. Allow it in the browser, or click the map."),
  { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
});

async function raceTrip(mine) {
  for (const key of ["from", "to"]) if (!ends[key]) {
    if (!$(`${key}Text`).value.trim()) return hint(key === "from" ? "Where are you starting?" : "Where are you going?");
    await search(key);
    if (!ends[key]) return;
    mine = attempt;
  }
  hint("Checking streetcars...");
  const r = await get("/api/trip", { from: ends.from, to: ends.to, speed: +$("speed").value });
  if (mine !== attempt) return;
  hint("");
  showOption(r, 0);
}

// Show and race one of the ways to get there.
function showOption(r, pick) {
  reset();
  const o = r.options[pick], spots = (t) => t.map(([, lat, lon]) => [lat, lon]);
  reportTrip(r, pick);
  L.polyline(spots(r.human), { color: BLUE, weight: 5, opacity: 0.7 }).addTo(track);
  for (const leg of o?.legs ?? []) {
    if (leg.kind === "walk") L.polyline(spots(leg.track), { color: RED, weight: 4, dashArray: "2 8" }).addTo(track);
    if (leg.kind === "ride") L.polyline(spots(leg.track), { color: RED, weight: 5, opacity: 0.75 })
      .bindTooltip(el("span", `${leg.route}: ${leg.on} to ${leg.to}`), { sticky: true }).addTo(track);
  }
  map.fitBounds(L.featureGroup(track.getLayers()).getBounds(), { padding: [50, 50] });
  liveRoutes = [...new Set((o?.legs ?? []).filter((l) => l.route_id).map((l) => l.route_id))];
  showCars();
  const all = o?.legs.flatMap((l) => l.track);
  const face = (t) => {
    const leg = o.legs.find((l) => t <= l.track.at(-1)[0]) ?? o.legs.at(-1);
    return leg.kind === "walk" ? "🚶" : leg.kind === "wait" ? "🧍" : leg.bus ? "🚌" : "🚋";
  };
  animate({
    total: Math.max(r.walk, o?.total ?? 0),
    human: (t) => [along(r.human, t), t / Math.max(1, r.walk)],
    car: o && ((t) => [along(all, t), t / o.total]),
    face: o && face,
  });
}

function reportTrip(r, pick) {
  const o = r.options[pick], km = (r.distance / 1000).toFixed(1);
  const rides = o?.legs.filter((l) => l.kind === "ride") ?? [];
  const names = (option) => option.legs.filter((l) => l.kind === "ride").map((l) => `${l.bus ? "🚌" : "🚋"} ${l.route}`).join(" → ");
  const bus = rides.length > 0 && rides.every((l) => l.bus);
  const race = { walk: r.walk, feed_ok: r.feed_ok, car: o && { total: o.total, live: rides.every((l) => l.live), bus,
    vehicle: rides.length === 1 ? rides[0].vehicle : null },
    winner: !o || r.walk < o.total ? "human" : r.walk === o.total ? "tie" : "streetcar", margin: o && Math.abs(r.walk - o.total) };
  headline(race, bus ? "bus" : "streetcar", `${km} km on foot. ` + (o
    ? `Riding takes ${words(o.total)} door to door${rides.length > 1 ? `, with ${rides.length - 1} transfer${rides.length > 2 ? "s" : ""}` : ""}.`
    : "No streetcars connect these two places in the next two hours."));
  const notes = [];
  if (rides.length > 1) {
    const live = rides.filter((l) => l.live).length;
    notes.push(live === rides.length ? "All rides use live predictions." : live
      ? "Some rides use live predictions, the rest use the schedule." : $("source").textContent);
    const waits = o.legs.filter((l) => l.kind === "wait").slice(1);
    if (waits.some((l) => l.seconds < 120)) notes.push("Tight connection: under 2 minutes to spare.");
  } else notes.push($("source").textContent);
  if (!r.real_streets) notes.push("Walks are estimated from straight lines.");
  $("source").textContent = notes.join(" ");
  $("reach").textContent = "";
  $("stops").replaceChildren();
  $("options").replaceChildren(...(r.options.length > 1 ? r.options.map((option, i) => {
    const b = el("button", names(option));
    b.type = "button";
    b.setAttribute("aria-pressed", i === pick);
    b.append(el("span", words(option.total)));
    b.addEventListener("click", () => showOption(r, i));
    return b;
  }) : []));
  $("legs").replaceChildren(...(o?.legs ?? []).map((l) => {
    const li = el("li", l.kind === "ride" ? `Ride the ${l.route} to ${l.to}` : l.kind === "wait" ? `Wait for the ${l.route}`
      : l.to ? `Walk to ${l.to}` : "Walk to your destination");
    li.append(el("b", words(l.seconds)));
    return li;
  }));
  // Leaves the start out on purpose: it may be someone's home.
  share(`StreetCar vs Human, to ${ends.to.name} (${km} km)${rides.length ? `\nvia ${rides.map((l) => l.route).join(" → ")}` : ""}`, race, bus);
}

// ---------- pick stops ----------
const current = () => directions[$("direction").selectedIndex];

function listFinishes() {
  const { stops } = current(), start = +$("from").value, old = +$("to").value;
  const later = stops.map((s, i) => [i, s.name]).slice(start + 1);
  const keep = later.findIndex(([i]) => i === old);
  fill($("to"), later, keep >= 0 ? keep : Math.min(5, later.length - 1));
  draw();
}

function draw() {
  if (mode !== "stops") return;
  reset();
  track.clearLayers();
  const { shape, stops } = current(), a = +$("from").value, b = +$("to").value;
  L.polyline(shape, { color: RED, weight: 4, opacity: 0.55 }).addTo(track);
  stops.forEach((s, i) => {
    const end = i === a || i === b;
    L.circleMarker([s.lat, s.lon], { radius: end ? 9 : 5, color: "#1b1d21", weight: 2,
      fillColor: end ? "#f2a900" : "#fff", fillOpacity: 1 })
      .bindTooltip(el("span", (i === a ? "Start: " : i === b ? "Finish: " : "") + s.name))
      .on("click", () => {
        // After the start: move the finish. Otherwise: move the start.
        if (i > a) { $("to").value = i; draw(); }
        else if (i < stops.length - 1) { $("from").value = i; listFinishes(); }
      }).addTo(track);
  });
  map.fitBounds(stops.slice(a, b + 1).map((s) => [s.lat, s.lon]), { padding: [60, 60], maxZoom: 16 });
}

function showDirection() {
  fill($("from"), current().stops.slice(0, -1).map((s, i) => [i, s.name]));
  $("to").replaceChildren();
  listFinishes();
}

async function showRoute() {
  const route = $("route").value;
  const found = await get(`/api/directions?route=${encodeURIComponent(route)}`);
  if (route !== $("route").value) return;
  directions = found;
  fill($("direction"), directions.map((d) => [d.id, d.headsign || "Unnamed direction"]));
  showDirection();
  if (mode === "stops") { liveRoutes = [route]; showCars(); }
}

async function raceStops(mine) {
  const a = +$("from").value, b = +$("to").value;
  const r = await get(`/api/race?direction=${$("direction").value}&from=${a}&to=${b}&speed=${$("speed").value}`);
  if (mine !== attempt) return;
  reportStops(r, a, b);
  const { shape, stops } = current(), place = walker(shape), base = stops[a].along;
  const at = (m) => [place(base + m), m / r.distance];
  const line = r.car?.timeline.map(([t, m]) => [t, m]);
  animate({
    total: Math.max(r.walk, r.car?.total ?? 0),
    human: (t) => at((r.distance * Math.min(t, r.walk)) / Math.max(1, r.walk)),
    car: line && ((t) => at(along(line, t)[0])),
    face: line && (() => (r.car.bus ? "🚌" : "🚋")),
  });
}

function reportStops(r, a, b) {
  const { stops } = current(), km = (r.distance / 1000).toFixed(1);
  const ride = r.car?.bus ? "bus" : "streetcar", Ride = r.car?.bus ? "Bus" : "Streetcar";
  headline(r, ride, r.car
    ? `${km} km. The ${ride} needs ${words(r.car.wait)} to show up and ${words(r.car.ride)} to get there.`
    : `${km} km. Nothing is listed for this trip in the next two hours.${r.next_at ? ` The next one is scheduled for ${r.next_at}.` : ""}`);
  $("legs").replaceChildren();
  $("options").replaceChildren();
  const loses = r.board.findIndex((s) => s.ride !== null && s.ride <= s.walk);
  $("reach").textContent = loses === 0 ? `The ${ride} wins from the very first stop`
    : loses < 0 ? "Walking wins all the way to the end of the line"
      : `Walking wins as far as ${stops[r.board[loses - 1].index].name}`;
  $("stops").replaceChildren(...r.board.map((s) => {
    const li = el("li", stops[s.index].name), human = s.ride === null || s.walk < s.ride;
    const who = el("b", s.ride === null ? "Human (no ride)" : `${human ? "Human" : Ride} by ${words(Math.abs(s.ride - s.walk))}`);
    who.className = human ? "human" : "car";
    li.append(who);
    return li;
  }));
  share(`StreetCar vs Human, ${$("route").selectedOptions[0].text}\n${stops[a].name} to ${stops[b].name} (${km} km)`, r, r.car?.bus);
}

// ---------- shared result and animation ----------
function headline(r, ride, detail) {
  $("verdict").textContent = r.winner === "tie" ? "Dead heat."
    : r.winner === "human" ? (r.car ? `Walk. You win by ${words(r.margin)}.` : mode === "trip" ? "Walk." : "Walk. Nothing is coming.")
      : `Wait. The ${ride} wins by ${words(r.margin)}.`;
  if (mode === "trip") $("verdict").textContent = $("verdict").textContent.replace(/^Wait\./, "Ride.");
  $("verdict").className = r.winner === "streetcar" ? "car" : "human";
  $("detail").textContent = detail;
  $("carName").textContent = ride === "bus" ? "Bus" : "Streetcar";
  $("timeCar").textContent = r.car ? clock(r.car.total) : "none";
  $("timeHuman").textContent = clock(r.walk);
  $("source").textContent = !r.car ? "" : r.car.live
    ? `Based on a live arrival prediction${r.car.vehicle ? ` for ${ride} ${r.car.vehicle}` : ""}.`
    : r.feed_ok ? "No live prediction for this trip, so this uses the schedule."
      : "The live feed isn't responding, so this uses the schedule.";
  $("result").hidden = false;
}

function share(title, r, bus) {
  shareText = `${title}\n${bus ? "🚌" : "🚋"} ${r.car ? clock(r.car.total) : "none"}  🚶 ${clock(r.walk)}\n${$("verdict").textContent}`;
  $("share").textContent = "Copy result";
}

// Rows of [time, ...values], interpolated at time t.
function along(rows, t) {
  if (t <= rows[0][0]) return rows[0].slice(1);
  for (let i = 1; i < rows.length; i++) {
    const [t0, ...from] = rows[i - 1], [t1, ...to] = rows[i];
    if (t <= t1) return from.map((v, k) => v + (to[k] - v) * ((t - t0) / (t1 - t0 || 1)));
  }
  return rows.at(-1).slice(1);
}

// Returns a function: metres along the track -> [lat, lon]
function walker(shape) {
  const rows = [[0, ...shape[0]]];
  for (let i = 1; i < shape.length; i++) rows.push([rows[i - 1][0] + map.distance(shape[i - 1], shape[i]), ...shape[i]]);
  return (m) => along(rows, m);
}

function animate({ total, human, car, face }) {
  const marker = (emoji, kind, z) => L.marker((kind === "h" ? human : car)(0)[0],
    { icon: L.divIcon({ html: emoji, className: `runner ${kind}`, iconSize: [36, 36] }), zIndexOffset: z }).addTo(runners);
  const h = marker("🚶", "h", 900), c = car && marker(face(0), "c", 800);
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches, began = performance.now();
  const bar = (id, f) => { $(id).style.width = `${100 * Math.min(1, f)}%`; };
  bar("barCar", 0);
  $("clock").hidden = false;
  const step = (now) => {
    const t = still ? total : Math.min(total, Math.max(0, (now - began) / 9000) * total);
    const [spot, done] = human(t);
    h.setLatLng(spot);
    bar("barHuman", done);
    if (c) {
      const [where, far] = car(t);
      c.setLatLng(where);
      c.getElement().textContent = face(t);
      bar("barCar", far);
    }
    $("clock").textContent = `${clock(t)} elapsed`;
    if (t < total) frame = requestAnimationFrame(step);
  };
  frame = requestAnimationFrame(step);
}

// ---------- buttons ----------
$("go").addEventListener("click", async () => {
  reset();
  if (mode === "stops") draw();
  $("go").disabled = true;
  try {
    await (mode === "trip" ? raceTrip : raceStops)(attempt);
  } catch (err) {
    mode === "trip" ? hint(err.message) : alert(err.message);
  } finally {
    $("go").disabled = false;
  }
});
$("share").addEventListener("click", async () => {
  await navigator.clipboard.writeText(shareText);
  $("share").textContent = "Copied";
});
$("tabTrip").addEventListener("click", () => setMode("trip"));
$("tabStops").addEventListener("click", () => setMode("stops"));
for (const id of ["tripForm", "stopForm"]) $(id).addEventListener("submit", (e) => e.preventDefault());
$("route").addEventListener("change", showRoute);
$("direction").addEventListener("change", showDirection);
$("from").addEventListener("change", listFinishes);
$("to").addEventListener("change", draw);
$("speed").addEventListener("change", reset);

(async () => {
  const routes = await get("/api/routes");
  fill($("route"), routes.map((r) => [r.id, `${r.short} ${r.name}`]));
  await showRoute();
  setInterval(showCars, 20000);
})();
