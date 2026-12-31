// Browser implementation of optimize.py and replay.py. The worker owns the HiGHS instance.
const K = 8,
  reserve = 3;
const sum = (values) => values.reduce((a, b) => a + b, 0);
function distance(a, b) {
  const rad = Math.PI / 180;
  const x =
    Math.sin(((a.lat - b.lat) * rad) / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((a.lon - b.lon) * rad) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(Math.min(1, x)));
}

function expectedLoss(row, q) {
  let result = 0;
  for (let i = 0; i < reserve; i++) {
    if (i >= q) result += row[i - q];
    if (i >= -q) result += row[K + i + q];
  }
  return result;
}

function certain(counts) {
  return counts.map((pair) =>
    pair.flatMap((n) => Array.from({ length: K }, (_, i) => Number(n <= i))),
  );
}

function match(highs, edges, n, crews) {
  if (!edges.length || !crews) return [];
  // One column per positive-gain pair, two station rows and one shared crew row.
  const numRows = n + 1,
    numCols = edges.length;
  return highs.withModel(
    {
      numRows,
      numCols,
      colCost: edges.map((e) => -e.net),
      colLower: new Float64Array(numCols),
      colUpper: new Float64Array(numCols).fill(1),
      rowLower: new Float64Array(numRows),
      rowUpper: [...Array(n).fill(1), crews],
      integrality: new Int32Array(numCols).fill(highs.constants.variableType.integer),
      matrix: {
        format: "csc",
        numRows,
        numCols,
        starts: Int32Array.from({ length: numCols + 1 }, (_, i) => 3 * i),
        indices: edges.flatMap(({ i, j }) => [i, j, n]),
        values: new Float64Array(numCols * 3).fill(1),
      },
    },
    (model) => {
      model.options.set({ output_flag: false, time_limit: 3, mip_rel_gap: 0 });
      model.run();
      if (model.getModelStatus() !== highs.constants.modelStatus.optimal)
        throw Error("Solver could not certify the assignment.");
      const solution = model.getSolution().colValue;
      const chosen = edges.filter((_, k) => solution[k] > 0.5);
      if (
        chosen.length > crews ||
        new Set(chosen.flatMap((e) => [e.i, e.j])).size !== 2 * chosen.length
      )
        throw Error("Infeasible assignment.");
      return chosen.sort((a, b) => b.net - a.net);
    },
  );
}

function plan(highs, stations, predictions, pairs, limits) {
  const gains = predictions.map((row) => {
    if (
      row.length !== 2 * K ||
      row.some(
        (v, i) => !Number.isFinite(v) || v < 0 || v > 1 || (i % K !== 0 && v < row[i - 1] - 1e-6),
      )
    )
      throw Error("Invalid probability distribution.");
    const base = expectedLoss(row, 0);
    return { base, delta: Array.from({ length: 11 }, (_, k) => base - expectedLoss(row, k - 5)) };
  });
  const edges = [];
  for (const { i, j, km } of pairs) {
    const maxLoad = Math.min(limits.load, stations[i].bikes - 2, stations[j].docks - 2);
    let best;
    for (let q = 1; q <= maxLoad; q++) {
      const cost = 0.04 + 0.2 * km + 0.05 * q,
        pickup_gain = gains[i].delta[5 - q],
        delivery_gain = gains[j].delta[5 + q],
        net = pickup_gain + delivery_gain - cost;
      if (net > (best?.net ?? 1e-8))
        best = { i, j, km, bikes: q, pickup_gain, delivery_gain, cost, net };
    }
    if (best) edges.push(best);
  }
  const selected = match(highs, edges, stations.length, limits.crews);
  return {
    limits,
    candidates: edges.length,
    expected_shortage: sum(gains.map((g) => g.base)),
    net: sum(selected.map((e) => e.net)),
    moves: selected.map(({ i, j, ...m }) => ({
      ...m,
      from_id: stations[i].id,
      to_id: stations[j].id,
    })),
  };
}

function score(stations, actual, moves) {
  const changes = new Map();
  for (const m of moves) {
    changes.set(m.from_id, -m.bikes);
    changes.set(m.to_id, m.bikes);
  }
  let shortage = 0,
    outages = 0;
  actual.forEach(([bikes, docks], i) => {
    const capacity = bikes + docks;
    const after = Math.max(0, Math.min(capacity, bikes + (changes.get(stations[i].id) ?? 0)));
    for (const n of [after, capacity - after]) {
      shortage += Math.max(0, reserve - n);
      if (!n) outages++;
    }
  });
  return {
    shortage,
    outages,
    cost: shortage + sum(moves.map((m) => m.cost)),
    bikes: sum(moves.map((m) => m.bikes)),
    km: sum(moves.map((m) => m.km)),
  };
}

export function solve(highs, sample, limits) {
  const { stations, cdf, actual, tick } = sample;
  const { crews, load, radius } = limits;
  if (
    !Number.isInteger(crews) ||
    crews < 0 ||
    crews > 8 ||
    !Number.isInteger(load) ||
    load < 1 ||
    load > 5 ||
    !(radius >= 0.25 && radius <= 3)
  )
    throw Error("Invalid dispatch limits.");
  if (
    !stations.length ||
    new Set(stations.map((s) => s.id)).size !== stations.length ||
    cdf.length !== stations.length ||
    (actual && actual.length !== stations.length)
  )
    throw Error("Misaligned station data.");
  const pairs = [];
  stations.forEach((from, i) =>
    stations.forEach((to, j) => {
      if (i === j) return;
      const km = distance(from, to);
      if (km <= radius) pairs.push({ i, j, km });
    }),
  );
  const decide = (rows) => plan(highs, stations, rows, pairs, limits);
  const forecast = decide(cdf);
  const result = {
    tick,
    mode: actual ? "replay" : "live",
    plan: forecast,
    stations: stations.map((s, i) => ({
      ...s,
      empty: cdf[i][0],
      full: cdf[i][K],
      ...(actual ? { future_bikes: actual[i][0], future_docks: actual[i][1] } : {}),
    })),
  };
  if (actual) {
    const evaluate = (moves) => score(stations, actual, moves);
    result.scores = {
      unchanged: evaluate([]),
      reactive: evaluate(decide(certain(stations.map((s) => [s.bikes, s.docks]))).moves),
      forecast: evaluate(forecast.moves),
      oracle: evaluate(decide(certain(actual)).moves),
    };
    if (Object.values(result.scores).some((s) => s.cost + 1e-5 < result.scores.oracle.cost))
      throw Error("Replay violates the hindsight bound.");
  }
  return result;
}
