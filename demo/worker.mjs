import loadHighs from "./highs.mjs";
import { feed, predict, decodeForest } from "./live.mjs";
import { solve } from "./solver.mjs";

const operator = "https://api.cyclocity.fr/contracts/dublin/gbfs/";
let report, liveCase, model, highs, previous;

async function read(url, cache = "default") {
  const response = await fetch(url, {
    cache,
    credentials: "omit",
    referrerPolicy: "no-referrer",
    signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) throw Error("Data unavailable (" + response.status + ").");
  return response;
}

async function loadReport(mode) {
  const next = await (await read("./report.json", "no-store")).json();
  if (!/^[0-9a-f]{32}$/.test(next.run_id)) throw Error("Invalid release.");
  if (mode === "live") {
    const [info, status] = await Promise.all(
      ["station_information", "station_status"].map(async (name) =>
        (await read(operator + name + ".json", "no-store")).json(),
      ),
    );
    liveCase = feed(info, status, Math.floor(Date.now() / 1000));
    next.live = liveCase.status;
  }
  if (report?.run_id !== next.run_id) {
    model = undefined;
    previous = undefined;
  }
  report = next;
  return next;
}

async function sampleFor(mode, shift) {
  const directory = "./" + report.run_id + "/";
  if (mode === "live") {
    if (!liveCase.status.ready)
      throw Error("Insufficient fresh stations. Live assignments withheld.");
    if (!model) {
      const bytes = await (await read(directory + "forest.bin")).arrayBuffer();
      model = await decodeForest(bytes, report.browser_model_sha256);
    }
    liveCase.cdf ??= predict(model, liveCase.stations, liveCase.stamp);
    return liveCase;
  }
  const expected = report.replay.results[shift]?.tick;
  if (!expected) throw Error("Unknown replay shift.");
  if (previous?.tick === expected) return previous;
  const sample = await (await read(directory + shift + ".json")).json();
  if (sample.tick !== expected || !sample.actual) throw Error("Inconsistent replay release.");
  previous = sample;
  return sample;
}

async function request(url, mode) {
  if (url === "/v1/report") return loadReport(mode);
  const query = new URL(url, location.origin).searchParams;
  const sample = await sampleFor(mode, Number(query.get("shift")));
  if (!highs)
    highs = await loadHighs({ locateFile: (file) => new URL(file, import.meta.url).href });
  const result = solve(highs, sample, {
    crews: Number(query.get("crews")),
    load: Number(query.get("load")),
    radius: Number(query.get("radius")),
  });
  const expires = sample.status?.expires;
  if (expires && Date.now() > expires * 1000)
    throw Error("The station feed expired. Live assignments withheld.");
  return { ...result, run_id: report.run_id, expires };
}

// Serialize requests so a slow shift download cannot replace a newer release mid-solve.
let pending = Promise.resolve();
self.onmessage = ({ data: { id, url, mode } }) => {
  pending = pending.then(async () => {
    try {
      self.postMessage({ id, result: await request(url, mode) });
    } catch (error) {
      self.postMessage({ id, error: error.message || "Planner unavailable." });
    }
  });
};
