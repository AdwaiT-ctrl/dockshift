import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { feed, decodeForest, predict } from "./live.mjs";

const readJSON = (file) => JSON.parse(readFileSync(file));
const report = readJSON("dist/report.json");
const base = "dist/" + report.run_id + "/";
const source = readJSON(base + "0.json");
const reference = readJSON("build/reference.json");
const bytes = readFileSync(base + "forest.bin");
const model = await decodeForest(bytes, report.browser_model_sha256);
const stamp = Date.parse(source.tick) / 1000;
const predicted = predict(model, source.stations, stamp);
assert.deepEqual(predicted, reference);
await assert.rejects(
  () => decodeForest(bytes.subarray(1), report.browser_model_sha256),
  /integrity/,
);

// Exercise the GBFS contract with recorded station inventories and controlled clock boundaries.
const message = (stations) => ({ last_updated: stamp, version: "2.3", data: { stations } });
const info = message(
  source.stations.map((s) => ({
    station_id: String(s.id),
    name: s.name,
    lat: s.lat,
    lon: s.lon,
    capacity: s.bikes + s.docks,
  })),
);
const status = message(
  source.stations.map((s) => ({
    station_id: String(s.id),
    last_reported: stamp,
    is_installed: true,
    is_renting: true,
    is_returning: true,
    num_bikes_available: s.bikes,
    num_docks_available: s.docks,
  })),
);
const partial = (n) => message(status.data.stations.slice(0, n));
assert.equal(feed(info, partial(49), stamp).status.ready, false);
assert.equal(feed(info, partial(50), stamp + 300).status.ready, true);
assert.equal(feed(info, status, stamp + 301).status.ready, false);
assert.throws(() => feed(info, status, stamp - 61));
assert.throws(() => feed(info, message([...status.data.stations, status.data.stations[0]]), stamp));
status.data.stations[0].last_reported = stamp - 601;
status.data.stations[1].is_renting = false;
status.data.stations[2].num_bikes_available = 150;
assert.equal(feed(info, status, stamp).status.eligible, source.stations.length - 3);
console.log("Checked expiry, coverage and exact model parity for", predicted.length, "stations.");
