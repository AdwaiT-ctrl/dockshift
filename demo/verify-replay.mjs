import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import loadHighs from "highs";
import { solve } from "./solver.mjs";

const highs = await loadHighs();
const report = JSON.parse(readFileSync("state/report.json"));
const cases = new Map(
  report.replay.results.map(({ tick }, i) => {
    const obj = JSON.parse(
      gunzipSync(readFileSync("state/runs/" + report.run_id + "/" + i + ".json.gz")),
    );
    assert.equal(obj.tick, tick);
    return [tick, obj];
  }),
);
const [header, ...lines] = readFileSync("docs/replay.csv", "utf8").trim().split(/\r?\n/);
const keys = header.split(",");
const tolerance = 1e-5;
for (const line of lines) {
  const values = line.split(",");
  const expected = Object.fromEntries(keys.map((k, i) => [k, values[i]]));
  const sample = cases.get(expected.tick);
  const out = solve(highs, sample, {
    crews: +expected.crews,
    load: +expected.load,
    radius: +expected.radius,
  });
  for (const [policy, metrics] of Object.entries(out.scores)) {
    for (const [key, value] of Object.entries(metrics)) {
      const name = policy + "_" + key;
      assert.ok(
        Math.abs(value - Number(expected[name])) < tolerance,
        [expected.tick, expected.scenario, name, value, expected[name]].join(" "),
      );
    }
  }
}
assert.equal(cases.size, 84);
assert.equal(lines.length, 588);
const first = cases.values().next().value;
const zero = solve(highs, first, { crews: 0, load: 5, radius: 3 });
assert.equal(zero.plan.moves.length, 0);
assert.equal(zero.scores.forecast.cost, zero.scores.unchanged.cost);
assert.throws(() => solve(highs, first, { crews: 9, load: 5, radius: 3 }));
console.log("Matched", lines.length, "reference scenarios across", cases.size, "shifts.");
