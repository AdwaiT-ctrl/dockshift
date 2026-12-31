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
const nameOf = (s) =>
  s.name
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .replace(/(['’])S\b/g, "$1s");
let mode = "replay",
  selectedRoute,
  report,
  sequence = 0,
  expiry,
  timer;
async function get(url) {
  // GitHub Pages runs the same requests in a dedicated browser worker.
  if (window.dockShiftDemo) return window.dockShiftDemo(url, mode);
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error((await r.json()).detail || "Service unavailable");
  return r.json();
}
function part(tag, content) {
  const node = document.createElement(tag);
  node.textContent = content;
  return node;
}
function settings() {
  text("cv", el("crews").value);
  text("lv", el("load").value);
  text("rv", el("radius").value + " km");
  el("radius").setAttribute("aria-valuetext", el("rv").textContent);
  for (const control of document.querySelectorAll("input[type=range]")) {
    const fraction = (control.valueAsNumber - control.min) / (control.max - control.min);
    control.style.setProperty("--progress", pct(fraction));
  }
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
  const selected = moves[active];
  const target = selected?.to_id ?? stations[0].id;
  const dots = [];
  for (let x = 30; x < 700; x += 64)
    draw("path", { d: "M" + x + " 0 v390", stroke: "#92b5ac", opacity: 0.1 });
  for (let y = 34; y < 390; y += 64)
    draw("path", { d: "M0 " + y + " h700", stroke: "#92b5ac", opacity: 0.1 });
  draw(
    "text",
    { x: 18, y: 28, fill: "#cedcd6", "font-size": 15 },
    selected ? "Transfer " + (active + 1) + " · " + fmt(selected.km, 2) + " km" : "Dublin",
  );
  draw("text", { x: 680, y: 28, "text-anchor": "end", fill: "#a8c6bf", "font-size": 14 }, "N ↑");
  draw("path", {
    d: "M18 365v5 h" + scale / 111.2 + " v-5",
    stroke: "#b2ccc3",
    "stroke-width": 2,
    fill: "none",
  });
  draw("text", { x: 18, y: 358, fill: "#b2ccc3", "font-size": 12 }, "1 km");
  let inspected;
  function inspect(s, dot) {
    inspected?.classList.remove("inspected");
    inspected = dot;
    dot.classList.add("inspected");
    const station = part("div", "");
    station.append(
      part("b", nameOf(s)),
      part("span", s.bikes + " bikes · " + s.docks + " open docks"),
    );
    const risk = part("div", "");
    risk.append(
      part("b", "Risk in 60 min"),
      part("span", pct(s.empty) + " empty · " + pct(s.full) + " full"),
    );
    el("detail").replaceChildren(station, risk);
    if (data.mode === "replay") {
      const actual = part("div", "");
      actual.append(
        part("b", "Recorded after 60 min"),
        part("span", s.future_bikes + " bikes · " + s.future_docks + " open docks"),
      );
      el("detail").append(actual);
    }
  }
  // Keep a single tab stop even when the network has hundreds of stations.
  let current = stations.findIndex((s) => s.id === target);
  stations.forEach((s, index) => {
    const [cx, cy] = pos.get(s.id),
      r = Math.max(s.full, s.empty);
    const dot = draw("circle", {
      cx,
      cy,
      r: 4 + 4 * r,
      fill: r < 0.2 ? "#87a49d" : s.empty > s.full ? "#ff9871" : "#6ccbf4",
      stroke: "#102e2c",
      "stroke-width": 1.3,
      tabindex: index === current ? 0 : -1,
      role: "button",
      "aria-label": nameOf(s),
    });
    dots.push(dot);
    dot.onpointerenter = () => inspect(s, dot);
    dot.onfocus = dot.onclick = () => {
      dots[current].setAttribute("tabindex", -1);
      dot.setAttribute("tabindex", 0);
      current = index;
      inspect(s, dot);
    };
    dot.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        inspect(s, dot);
        return;
      }
      const keys = {
        ArrowLeft: index - 1,
        ArrowUp: index - 1,
        ArrowRight: index + 1,
        ArrowDown: index + 1,
        Home: 0,
        End: dots.length - 1,
      };
      if (Object.hasOwn(keys, e.key)) {
        e.preventDefault();
        dots[(keys[e.key] + dots.length) % dots.length].focus();
      }
    };
  });
  const ordered = moves
    .map((m, i) => [m, i])
    .sort((a, b) => Number(a[1] === active) - Number(b[1] === active));
  for (const [m, i] of ordered) {
    const [x, y] = pos.get(m.from_id),
      [u, v] = pos.get(m.to_id),
      a = Math.atan2(v - y, u - x);
    const chosen = i === active;
    const color = chosen ? "#d0ff79" : "#c0d5be";
    if (chosen) {
      draw("circle", {
        cx: u,
        cy: v,
        r: 13,
        stroke: color,
        "stroke-width": 2.5,
        fill: "none",
        "pointer-events": "none",
      });
    }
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
      "stroke-width": chosen ? 4 : 2.5,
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
      class: "origin",
      r: chosen ? 14 : 11,
      fill: color,
      stroke: "#102e2c",
      "stroke-width": 2,
      "pointer-events": "none",
    });
    draw(
      "text",
      {
        x,
        y,
        "dominant-baseline": "central",
        fill: "#102e2c",
        "font-size": chosen ? 16 : 14,
        "font-weight": 600,
        "text-anchor": "middle",
        "pointer-events": "none",
      },
      i + 1,
    );
  }
  inspect(stations[current], dots[current]);
}
function render(data) {
  const { plan, stations, scores } = data;
  const names = new Map(stations.map((s) => [s.id, nameOf(s)]));
  text(
    "coverage",
    stations.length + " stations · " + plan.candidates.toLocaleString("en-GB") + " viable pairs",
  );
  text("n", plan.moves.length + (plan.moves.length === 1 ? " crew used" : " crews used"));
  const bikes = plan.moves.reduce((sum, m) => sum + m.bikes, 0);
  const km = plan.moves.reduce((sum, m) => sum + m.km, 0);
  text(
    "total",
    bikes + (bikes === 1 ? " bike" : " bikes") + " · " + fmt(km, 2) + " km straight-line distance",
  );
  const list = el("moves");
  list.replaceChildren();
  const choose = (i) => {
    const m = plan.moves[i];
    selectedRoute = m;
    [...list.children].forEach((b, j) => b.setAttribute("aria-pressed", String(j === i)));
    if (m) {
      const values = part("div", "");
      values.className = "gain";
      for (const [name, value] of [
        ["Pickup", m.pickup_gain],
        ["Delivery", m.delivery_gain],
        ["Cost", m.cost],
        ["Net gain", m.net],
      ]) {
        const item = part("div", name);
        item.append(part("b", fmt(value, 2)));
        values.append(item);
      }
      el("why").replaceChildren(
        part("b", "Transfer " + (i + 1) + " · Expected shortage reduction in points"),
        values,
      );
    } else {
      text(
        "why",
        plan.limits.crews === 0
          ? "No crews available. Increase the crew limit to assign a transfer."
          : "No transfers reduce expected cost within these limits.",
      );
    }
    stationMap(data, i);
  };
  plan.moves.forEach((m, i) => {
    const btn = document.createElement("button");
    btn.className = "trip";
    const pickup = names.get(m.from_id),
      delivery = names.get(m.to_id);
    const route = part("span", "");
    route.append(part("span", pickup), part("span", delivery));
    const qty = part("b", m.bikes + (m.bikes === 1 ? " bike" : " bikes"));
    const distance = fmt(m.km, 2) + " km";
    btn.setAttribute(
      "aria-label",
      "Transfer " +
        (i + 1) +
        " from " +
        pickup +
        " to " +
        delivery +
        ", " +
        qty.textContent +
        ", " +
        distance,
    );
    qty.append(part("small", distance));
    btn.append(part("i", i + 1), route, qty);
    btn.onclick = () => choose(i);
    list.append(btn);
  });
  const previous = plan.moves.findIndex(
    (m) => m.from_id === selectedRoute?.from_id && m.to_id === selectedRoute?.to_id,
  );
  choose(Math.max(0, previous));
  // Keep the selection visible after a plan refresh without scrolling the page.
  const chosen = list.querySelector('[aria-pressed="true"]');
  if (chosen) {
    const container = list.getBoundingClientRect(),
      item = chosen.getBoundingClientRect();
    if (item.bottom > container.bottom) list.scrollTop += item.bottom - container.bottom;
    else if (item.top < container.top) list.scrollTop -= container.top - item.top;
  }
  el("compare").hidden = !scores;
  if (scores) {
    const diff = scores.reactive.cost - scores.forecast.cost;
    el("delta").classList.toggle("worse", diff <= -0.005);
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
function scheduleRefresh(delay) {
  clearTimeout(timer);
  timer = setTimeout(load, delay);
}
async function solve() {
  const gen = ++sequence;
  clearTimeout(timer);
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
  } finally {
    if (gen === sequence) scheduleRefresh(120000);
  }
}
async function load() {
  const gen = ++sequence;
  clearTimeout(timer);
  try {
    const latest = await get("/v1/report");
    if (gen !== sequence) return;
    report = latest;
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
    if (gen !== sequence) return;
    text("status", e.message + ". Checking again shortly.");
    el("body").hidden = true;
    scheduleRefresh(15000);
  }
}
for (const id of ["live", "replay"])
  el(id).onclick = () => {
    if (mode === id && !el("body").hidden) return;
    clearTimeout(expiry);
    mode = id;
    selectedRoute = undefined;
    for (const key of ["replay", "live"])
      el(key).setAttribute("aria-pressed", String(key === mode));
    text(
      "status",
      id === "live" ? "Checking live station coverage…" : "Loading historical replay…",
    );
    el("body").hidden = true;
    load();
  };
for (const id of ["shift", "crews", "load", "radius"]) {
  el(id).onchange = () => {
    if (id === "shift") selectedRoute = undefined;
    solve();
  };
  el(id).oninput = settings;
}
el("reset").onclick = () => {
  el("crews").value = 4;
  el("load").value = 5;
  el("radius").value = 1.5;
  solve();
};
load();
