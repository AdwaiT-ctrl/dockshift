"""Paired, independent shift replays under identical dispatch constraints."""

from datetime import UTC, datetime

import numpy as np

from .model import SEED, Panel, cdf
from .optimize import Limits, inventory, plan, replay_cost

HOURS = (7, 9, 16, 18)


def score_shift(stations: list[dict], pred: np.ndarray, actual: np.ndarray, limits: Limits) -> dict:
    # Decisions use only present-time inputs. The oracle supplies a hindsight bound.
    policy = plan(stations, pred, limits)
    reactive = plan(stations, cdf(inventory(stations)), limits)
    oracle = plan(stations, cdf(actual), limits)
    scores = {
        name: replay_cost(stations, actual, moves)
        for name, moves in (
            ("unchanged", []),
            ("reactive", reactive["moves"]),
            ("forecast", policy["moves"]),
            ("oracle", oracle["moves"]),
        )
    }
    if any(s["cost"] + 1e-5 < scores["oracle"]["cost"] for s in scores.values()):
        raise ValueError("Dispatch violated hindsight bound")
    return {"plan": policy, "scores": scores}


def summarize(results: list[dict]) -> dict:
    days = sorted({r["tick"][:10] for r in results})
    if len(days) < 14:
        raise ValueError("Not enough complete replay days")
    mean = {
        k: {m: float(np.mean([r["scores"][k][m] for r in results])) for m in v}
        for k, v in results[0]["scores"].items()
    }
    diff = np.array(
        [r["scores"]["reactive"]["cost"] - r["scores"]["forecast"]["cost"] for r in results]
    )
    keys = np.array([r["tick"][:10] for r in results])
    sums = np.array([diff[keys == d].sum() for d in days])
    counts = np.array([sum(keys == d) for d in days])
    draw = np.random.default_rng(SEED).integers(len(days), size=(2000, len(days)))
    estimates = sums[draw].sum(axis=1) / counts[draw].sum(axis=1)
    return {
        "shifts": len(results),
        "days": len(days),
        "wins": int((diff > 1e-6).sum()),
        "mean": mean,
        "improvement": float(diff.mean()),
        "ci95": np.quantile(estimates, [0.025, 0.975]).tolist(),
    }


def replay(panel: Panel, ix: np.ndarray, pred: np.ndarray) -> tuple[dict, list[dict]]:
    results = []
    cases = []
    times = panel.ts[ix]
    skipped = []
    for t in np.unique(times):
        if t // 3600 % 24 not in HOURS:
            continue
        mask = times == t
        rows = ix[mask]
        actual = panel.future[rows]
        tick = datetime.fromtimestamp(int(t), UTC).isoformat()
        if (actual < 0).any():
            skipped.append(tick)
            continue
        stations = panel.stations(rows)
        out = score_shift(stations, pred[mask], actual, Limits())
        results.append({"tick": tick, "scores": out["scores"]})
        cases.append(
            {
                "tick": tick,
                "stations": stations,
                "cdf": pred[mask].tolist(),
                "actual": actual.tolist(),
            }
        )
    summary = summarize(results)
    summary.update({"skipped": skipped, "results": results})
    return summary, cases
