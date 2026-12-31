// Keep the feed contract in sync with feed.py. No stale fallback for dispatches.
function requireValid(ok) {
  if (!ok) throw Error("Unexpected station feed. Live assignments withheld.");
}
const count = (n) => Number.isInteger(n) && n >= 0 && n <= 150;
function read(feed, info) {
  const rows = new Map();
  requireValid(
    feed?.version?.startsWith("2.") &&
      Number.isSafeInteger(feed.last_updated) &&
      Array.isArray(feed.data?.stations) &&
      feed.data.stations.length > 0,
  );
  for (const s of feed.data.stations) {
    const id = s.station_id;
    requireValid(typeof id === "string" && /^[1-9][0-9]{0,5}$/.test(id) && !rows.has(id));
    if (info) {
      requireValid(
        typeof s.name === "string" &&
          s.name.length > 0 &&
          s.name.length <= 160 &&
          Number.isFinite(s.lat) &&
          s.lat > 53.2 &&
          s.lat < 53.5 &&
          Number.isFinite(s.lon) &&
          s.lon > -6.5 &&
          s.lon < -6 &&
          count(s.capacity) &&
          s.capacity > 0,
      );
    } else {
      requireValid(
        count(s.num_bikes_available) &&
          count(s.num_docks_available) &&
          Number.isSafeInteger(s.last_reported) &&
          s.last_reported >= 0 &&
          [s.is_installed, s.is_renting, s.is_returning].every((v) => typeof v === "boolean"),
      );
    }
    rows.set(id, s);
  }
  return rows;
}

export function feed(info, status, now) {
  const sites = read(info, true),
    rows = read(status, false),
    stamp = status.last_updated;
  requireValid(stamp <= now + 60);
  const stations = [];
  for (const [id, s] of rows) {
    const age = stamp - s.last_reported,
      site = sites.get(id);
    const bikes = s.num_bikes_available,
      docks = s.num_docks_available;
    if (
      !s.is_installed ||
      !s.is_renting ||
      !s.is_returning ||
      age < -60 ||
      age > 600 ||
      !site ||
      bikes + docks <= 0 ||
      bikes + docks > site.capacity
    )
      continue;
    const { name, lat, lon } = site;
    stations.push({ id: Number(id), name, lat, lon, bikes, docks, age_s: Math.max(0, age) });
  }
  stations.sort((a, b) => a.id - b.id);
  // Accepted rows are at most 600 seconds old at the feed timestamp.
  const expires = stamp + 300;
  return {
    stamp,
    tick: new Date(stamp * 1000).toISOString(),
    stations,
    status: {
      eligible: stations.length,
      total: rows.size,
      expires,
      ready: stations.length >= 50 && now <= expires,
    },
  };
}

export function predict(forest, stations, stamp) {
  const phase = ((stamp % 86400) / 86400) * 2 * Math.PI;
  const weekday = (Math.floor(stamp / 86400) + 3) % 7;
  // Match the training feature precision, including the UTC time features.
  return stations.map(({ bikes, docks, lat, lon }) => {
    const x = new Float32Array([
      bikes,
      docks,
      bikes + docks,
      bikes / (bikes + docks),
      lat,
      lon,
      Math.sin(phase),
      Math.cos(phase),
      Number(weekday >= 5),
      weekday,
    ]);
    const result = Array(16).fill(0);
    for (let t = 0; t < 24; t++) {
      let i = forest[t],
        depth = 0;
      while (forest[i] >= 0) {
        if (++depth > 22) throw Error("Invalid model depth.");
        const goLeft = x[forest[i + 2]] <= forest[i + 3];
        i = forest[t] + 20 * forest[i + (goLeft ? 0 : 1)];
      }
      if (forest[i] !== -1) throw Error("Invalid model leaf.");
      for (let k = 0; k < 16; k++) result[k] += forest[i + 4 + k];
    }
    return result.map((total) => total / 24);
  });
}

export async function decodeForest(bytes, expectedHash) {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  if (Array.from(digest, (v) => v.toString(16).padStart(2, "0")).join("") !== expectedHash)
    throw Error("Model download failed the integrity check.");
  const stream = new Response(bytes).body.pipeThrough(new DecompressionStream("gzip"));
  return new Float64Array(await new Response(stream).arrayBuffer());
}
