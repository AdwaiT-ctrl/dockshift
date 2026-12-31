"use strict";
const el = (id) => document.getElementById(id);
const text = (id, msg) => {
  el(id).textContent = msg;
};
const fmt = (v, n = 1) => v.toFixed(n);
const pct = (v) => Math.round(v * 100) + "%";
const label = (tick) =>
  new Date(tick).toLocaleString("en-GB", {
    timeZone: "UTC",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
const nameOf = (s) => s.name.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
let mode = "replay",
  report,
  sequence = 0,
  expiry,
  timer;
async function get(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error((await r.json()).detail || "Service unavailable");
  return r.json();
}
function settings() {
  text("cv", el("crews").value);
  text("lv", el("load").value);
  text("rv", el("radius").value + " km");
}
function stationMap(data, active) {
  const svg = el("plot"),
    stations = data.stations,
    moves = data.plan.moves;
  const xs = stations.map((s) => s.lon),
    ys = stations.map((s) => s.lat);
  const lon = (Math.max(...xs) + Math.min(...xs)) / 2,
    lat = (Math.max(...ys) + Math.min(...ys)) / 2;
  const scale = Math.min(
    625 / Math.max(0.005, (Math.max(...xs) - Math.min(...xs)) * 0.597),
    310 / Math.max(0.005, Math.max(...ys) - Math.min(...ys)),
  );
  const pos = new Map(
    stations.map((s) => [s.id, [350 + (s.lon - lon) * scale * 0.597, 195 - (s.lat - lat) * scale]]),
  );
  const draw = (tag, attrs, str) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (str !== undefined) node.textContent = str;
    svg.append(node);
    return node;
  };
  svg.replaceChildren();
  for (let x = 30; x < 700; x += 64)
    draw("path", { d: "M" + x + " 0 v390", stroke: "#92b5ac", opacity: 0.16 });
  for (let y = 34; y < 390; y += 64)
    draw("path", { d: "M0 " + y + " h700", stroke: "#92b5ac", opacity: 0.16 });
  draw("text", { x: 18, y: 25, fill: "#a8c6bf", "font-size": 13 }, "DUBLIN   /   IE");
  draw("text", { x: 659, y: 25, fill: "#a8c6bf", "font-size": 14 }, "N ↑");
  draw("path", {
    d: "M18 365v5 h" + scale / 111.2 + " v-5",
    stroke: "#b2ccc3",
    "stroke-width": 2,
    fill: "none",
  });
  draw("text", { x: 18, y: 358, fill: "#b2ccc3", "font-size": 12 }, "1 km");
  function inspect(s) {
    const b = document.createElement("b");
    b.textContent = nameOf(s) + " · " + s.bikes + " bikes / " + s.docks + " open docks";
    el("detail").replaceChildren(
      b,
      "In 60 min · " +
        pct(s.empty) +
        " empty risk · " +
        pct(s.full) +
        " full risk" +
        (data.mode === "replay"
          ? " · Recorded " + s.future_bikes + " bikes / " + s.future_docks + " docks"
          : ""),
    );
  }
  for (const s of stations) {
    const [cx, cy] = pos.get(s.id),
      r = Math.max(s.full, s.empty);
    const dot = draw("circle", {
      cx,
      cy,
      r: 4 + 4 * r,
      fill: r < 0.2 ? "#7b9e97" : s.empty > s.full ? "#ff9871" : "#6ccbf4",
      stroke: "#102e2c",
      "stroke-width": 1.3,
      tabindex: 0,
      role: "button",
      "aria-label": s.name,
    });
    for (const ev of ["focus", "pointerenter", "click"]) dot.addEventListener(ev, () => inspect(s));
  }
  const ordered = moves
    .map((m, i) => [m, i])
    .sort((a, b) => Number(a[1] === active) - Number(b[1] === active));
  for (const [m, i] of ordered) {
    const [x, y] = pos.get(m.from_id),
      [u, v] = pos.get(m.to_id),
      a = Math.atan2(v - y, u - x);
    const color = i === active ? "#e1ff94" : "#a6d769";
    draw("line", {
      x1: x,
      y1: y,
      x2: u,
      y2: v,
      stroke: "#102e2c",
      "stroke-width": 7,
      "pointer-events": "none",
    });
    draw("line", {
      x1: x,
      y1: y,
      x2: u,
      y2: v,
      stroke: color,
      "stroke-width": i === active ? 4 : 2.5,
      "pointer-events": "none",
    });
    draw("path", {
      d: "M0 0L-12 6L-12 -6Z",
      fill: color,
      transform: "translate(" + u + " " + v + ") rotate(" + (a * 180) / Math.PI + ")",
      "pointer-events": "none",
    });
    draw("circle", {
      cx: x,
      cy: y,
      r: 11,
      fill: color,
      stroke: "#102e2c",
      "stroke-width": 2,
      "pointer-events": "none",
    });
    draw(
      "text",
      {
        x,
        y: y + 4.5,
        fill: "#102e2c",
        "font-size": 13,
        "font-weight": 700,
        "text-anchor": "middle",
        "pointer-events": "none",
      },
      i + 1,
    );
  }
  inspect(moves.length ? stations.find((s) => s.id === moves[active].to_id) : stations[0]);
}
function render(data) {
  const { plan, stations, scores } = data;
  const names = new Map(stations.map((s) => [s.id, nameOf(s)]));
  text("coverage", stations.length + " stations · " + plan.candidates + " viable pairs");
  text("n", plan.moves.length + (plan.moves.length === 1 ? " crew used" : " crews used"));
  text(
    "total",
    plan.moves.reduce((a, m) => a + m.bikes, 0) +
      " bikes · " +
      fmt(
        plan.moves.reduce((a, m) => a + m.km, 0),
        2,
      ) +
      " km · straight-line transfers",
  );
  const list = el("moves");
  list.replaceChildren();
  const choose = (i) => {
    const m = plan.moves[i];
    [...list.children].forEach((b, j) => b.setAttribute("aria-pressed", String(j === i)));
    text(
      "why",
      m
        ? "Transfer " +
            (i + 1) +
            " · Predicted shortage reduction at pickup " +
            fmt(m.pickup_gain, 2) +
            " and delivery " +
            fmt(m.delivery_gain, 2) +
            ". After " +
            fmt(m.cost, 2) +
            " cost, expected net gain is " +
            fmt(m.net, 2) +
            " points."
        : plan.limits.crews === 0
          ? "No crews available. Increase the crew limit to assign a transfer."
          : "No positive-gain transfers within the selected limits.",
    );
    stationMap(data, i);
  };
  plan.moves.forEach((m, i) => {
    const btn = document.createElement("button");
    btn.className = "trip";
    const id = document.createElement("i"),
      route = document.createElement("span"),
      km = document.createElement("small"),
      qty = document.createElement("b");
    id.textContent = i + 1;
    route.textContent = names.get(m.from_id) + " → " + names.get(m.to_id);
    qty.textContent = m.bikes + (m.bikes === 1 ? " bike" : " bikes");
    km.textContent = fmt(m.km, 2) + " km";
    qty.append(km);
    btn.append(id, route, qty);
    btn.onclick = () => choose(i);
    list.append(btn);
  });
  choose(0);
  el("compare").hidden = !scores;
  if (scores) {
    const diff = scores.reactive.cost - scores.forecast.cost;
    text(
      "delta",
      Math.abs(diff) < 0.005
        ? "Same cost as reactive"
        : fmt(Math.abs(diff), 2) + " points " + (diff > 0 ? "below" : "above") + " reactive",
    );
    const high = Math.max(1, ...Object.values(scores).map((s) => s.cost));
    el("bars").replaceChildren();
    for (const [key, name] of [
      ["unchanged", "No transfer"],
      ["reactive", "Reactive"],
      ["forecast", "DockShift"],
      ["oracle", "Hindsight bound"],
    ]) {
      const row = document.createElement("div");
      row.className = "barrow";
      const track = document.createElement("div"),
        fill = document.createElement("i"),
        v = document.createElement("b");
      fill.style.width = pct(scores[key].cost / high);
      track.append(fill);
      v.textContent = fmt(scores[key].cost, 2);
      row.append(name, track, v);
      el("bars").append(row);
    }
  }
}
async function solve() {
  const gen = ++sequence;
  clearTimeout(expiry);
  settings();
  for (const id of ["replay", "live"]) el(id).setAttribute("aria-pressed", String(id === mode));
  el("shiftbox").hidden = mode === "live";
  const query = new URLSearchParams({ mode });
  for (const key of ["shift", "crews", "load", "radius"]) query.set(key, el(key).value);
  try {
    const data = await get("/v1/plan?" + query);
    if (gen !== sequence) return;
    if (data.run_id !== report.run_id) return load();
    text("status", "");
    text(
      "subtitle",
      label(data.tick) +
        " UTC · 60-minute forecast · " +
        (mode === "live"
          ? "Live snapshot · Training data through " + report.evaluation.test_end
          : "Recorded shift"),
    );
    el("body").hidden = false;
    render(data);
    if (data.expires)
      expiry = setTimeout(
        () => {
          el("body").hidden = true;
          load();
        },
        Math.max(0, data.expires * 1000 - Date.now()),
      );
  } catch (e) {
    if (gen !== sequence) return;
    el("body").hidden = true;
    text("subtitle", mode === "live" ? "Live station coverage" : "Historical replay");
    text(
      "status",
      e.message +
        (mode === "live"
          ? " " +
            report.live.eligible +
            " of " +
            report.live.total +
            " stations passed checks at last refresh. At least 50 are required."
          : ""),
    );
  }
}
async function load() {
  clearTimeout(timer);
  try {
    report = await get("/v1/report");
    const { evaluation: v, replay: s, quality: q } = report;
    const before = el("shift").value;
    el("shift").replaceChildren(...s.results.map((r, i) => new Option(label(r.tick), i)));
    if (before && Number(before) < s.shifts) el("shift").value = before;
    text("studytitle", "Held-out evaluation · " + s.shifts + " shifts");
    text(
      "studytext",
      v.test_start +
        " to " +
        v.test_end +
        " · Default limits · " +
        s.wins +
        " wins over reactive · Day bootstrap 95% interval for mean cost savings [" +
        fmt(s.ci95[0], 2) +
        ", " +
        fmt(s.ci95[1], 2) +
        "] points.",
    );
    el("metrics").replaceChildren();
    for (const [key, value] of [
      ["Station-hours", v.test_rows.toLocaleString("en-US")],
      ["Forecast Brier score", fmt(v.forest.brier, 4)],
      ["Reactive cost", fmt(s.mean.reactive.cost, 2)],
      ["DockShift cost", fmt(s.mean.forecast.cost, 2)],
    ]) {
      const d = document.createElement("div"),
        b = document.createElement("b");
      b.textContent = value;
      d.append(key, b);
      el("metrics").append(d);
    }
    text(
      "sample",
      q.source_rows.toLocaleString("en-US") +
        " source rows · " +
        q.quarantined.toLocaleString("en-US") +
        " quarantined · MLflow " +
        report.run_id.slice(0, 10) +
        " · Replay data ends " +
        v.test_end,
    );
    el("study").hidden = false;
    await solve();
  } catch (e) {
    text("status", e.message + ". Checking again shortly.");
    el("body").hidden = true;
  }
  timer = setTimeout(load, report ? 120000 : 15000);
}
for (const id of ["live", "replay"])
  el(id).onclick = () => {
    mode = id;
    el("body").hidden = true;
    load();
  };
for (const id of ["shift", "crews", "load", "radius"]) {
  el(id).onchange = solve;
  el(id).oninput = settings;
}
el("reset").onclick = () => {
  el("crews").value = 4;
  el("load").value = 5;
  el("radius").value = 1.5;
  solve();
};
load();
