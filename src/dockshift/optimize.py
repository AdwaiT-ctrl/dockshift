"""One-hop transfer assignment with exact discrete expected shortage costs."""

from dataclasses import asdict, dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from .model import LOAD, RESERVE, K, check


@dataclass(frozen=True)
class Limits:
    crews: int = 4
    load: int = LOAD
    radius: float = 1.5

    def __post_init__(self):
        if not (0 <= self.crews <= 8 and 1 <= self.load <= LOAD and 0.25 <= self.radius <= 3.0):
            raise ValueError("Operating limits out of range")


def inventory(stations: list[dict]) -> np.ndarray:
    return np.asarray([(s["bikes"], s["docks"]) for s in stations], dtype=int)


def distances(stations: list[dict]) -> np.ndarray:
    lat, lon = np.radians([(s["lat"], s["lon"]) for s in stations]).T
    a = np.sin((lat[:, None] - lat) / 2) ** 2
    a += np.cos(lat[:, None]) * np.cos(lat) * np.sin((lon[:, None] - lon) / 2) ** 2
    return 12742 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def losses(pred: np.ndarray) -> np.ndarray:
    """Column LOAD+q is expected shortage after receiving q bikes and losing q docks."""
    check(pred)
    p = pred.reshape(-1, 2, K)
    # For unit h of reserve, a shortage occurs when original count <= h-1-q.
    # P(X<=k)=0 for negative k. The largest needed k is reserve+load-1.
    result = np.zeros((len(pred), 2 * LOAD + 1))
    for side, sign in enumerate((1, -1)):
        for j, q in enumerate(range(-LOAD, LOAD + 1)):
            thresholds = np.arange(RESERVE) - q * sign
            result[:, j] += p[:, side, thresholds[thresholds >= 0]].sum(axis=1)
    return result


def matching(i: np.ndarray, j: np.ndarray, value: np.ndarray, n: int, crews: int) -> np.ndarray:
    """Maximum-weight matching with a fleet cardinality constraint."""
    count = len(value)
    if not count or not crews:
        return np.empty(0, dtype=int)
    cols = np.arange(count)
    rows = np.concatenate((i, j, np.full(count, n)))
    a = coo_matrix((np.ones(3 * count), (rows, np.tile(cols, 3))), shape=(n + 1, count)).tocsc()
    solution = milp(
        -value,
        integrality=np.ones(count),
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(a, 0, np.r_[np.ones(n), crews]),
        options={"time_limit": 3.0, "mip_rel_gap": 0.0},
    )
    if not solution.success:
        raise RuntimeError(f"Assignment failed: {solution.message}")
    chosen = np.flatnonzero(solution.x > 0.5)
    if len(chosen) > crews or len(set(i[chosen]) | set(j[chosen])) != 2 * len(chosen):
        raise RuntimeError("Infeasible solver result")
    return chosen


def plan(stations: list[dict], pred: np.ndarray, limits: Limits = Limits()) -> dict:
    if (
        len(stations) != len(pred)
        or not stations
        or len({s["id"] for s in stations}) != len(stations)
    ):
        raise ValueError("Misaligned or duplicate station data")
    dist = distances(stations)
    now = inventory(stations)
    loss = losses(pred)
    base = loss[:, LOAD]
    delta = base[:, None] - loss
    i, j = np.where((dist <= limits.radius) & ~np.eye(len(now), dtype=bool))
    quantity = np.arange(1, limits.load + 1)
    # Endpoints are reserved exclusively. Loads have no cross-edge constraints,
    # so retaining the best feasible load per directed pair is exact.
    allowed = (now[i, 0, None] - quantity >= 2) & (now[j, 1, None] - quantity >= 2)
    penalty = 0.04 + 0.20 * dist[i, j, None] + 0.05 * quantity
    gain = delta[i[:, None], LOAD - quantity] + delta[j[:, None], LOAD + quantity]
    net = np.where(allowed, gain - penalty, -np.inf)
    best = net.argmax(axis=1)
    weight = net[np.arange(len(i)), best]
    eligible = np.flatnonzero(weight > 1e-8)
    chosen = matching(i[eligible], j[eligible], weight[eligible], len(now), limits.crews)
    moves = []
    for k in eligible[chosen]:
        a, b = i[k], j[k]
        q = int(best[k] + 1)
        moves.append(
            {
                "from_id": stations[a]["id"],
                "to_id": stations[b]["id"],
                "bikes": q,
                "km": float(dist[a, b]),
                "cost": float(penalty[k, q - 1]),
                "net": float(weight[k]),
                "pickup_gain": float(delta[a, LOAD - q]),
                "delivery_gain": float(delta[b, LOAD + q]),
            }
        )
    return {
        "limits": asdict(limits),
        "moves": sorted(moves, key=lambda m: -m["net"]),
        "candidates": len(eligible),
        "expected_shortage": float(base.sum()),
        "net": sum(m["net"] for m in moves),
    }


def replay_cost(stations: list[dict], actual: np.ndarray, moves: list[dict]) -> dict:
    """Evaluate one isolated shift using the recorded future state as reference."""
    after = actual.copy()
    if after.shape != (len(stations), 2) or np.any(after < 0):
        raise ValueError("Missing outcome")
    by_id = {s["id"]: i for i, s in enumerate(stations)}
    for move in moves:
        q = move["bikes"]
        after[by_id[move["from_id"]]] += (-q, q)
        after[by_id[move["to_id"]]] += (q, -q)
    after = np.clip(after, 0, actual.sum(axis=1)[:, None])
    deficit = int(np.maximum(RESERVE - after, 0).sum())
    return {
        "shortage": deficit,
        "cost": deficit + sum(m["cost"] for m in moves),
        "outages": int((after == 0).sum()),
        "km": sum(m["km"] for m in moves),
        "bikes": sum(m["bikes"] for m in moves),
    }
