"""Multi-output distribution regression and time-ordered forecast evaluation."""

from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import duckdb
import numpy as np
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import average_precision_score

from .bronze import atomic

SEED = 731
RESERVE = 3
LOAD = 5
K = RESERVE + LOAD
GRID = [(16, 0.8), (60, 0.8), (16, 1.0)]
TREES = 24
FEATURES = [
    "bikes",
    "docks",
    "usable",
    "fraction",
    "latitude",
    "longitude",
    "hour_sin",
    "hour_cos",
    "weekend",
    "weekday",
]


def design(bikes, docks, lat, lon, ts) -> np.ndarray:
    # Hourly training and live scoring share this exact feature contract.
    phase = (ts % 86400) / 86400 * 2 * np.pi
    weekday = (ts // 86400 + 3) % 7
    x = np.column_stack(
        [
            bikes,
            docks,
            bikes + docks,
            bikes / (bikes + docks),
            lat,
            lon,
            np.sin(phase),
            np.cos(phase),
            weekday >= 5,
            weekday,
        ]
    ).astype(np.float32)
    if x.shape[1] != len(FEATURES) or not np.isfinite(x).all():
        raise ValueError("Invalid feature matrix")
    return x


def cdf(inventory: np.ndarray) -> np.ndarray:
    if (
        inventory.ndim != 2
        or inventory.shape[1] != 2
        or not np.isfinite(inventory).all()
        or (inventory < 0).any()
    ):
        raise ValueError("Expected nonnegative bike and dock inventory")
    return (inventory[:, :, None] <= np.arange(K)).reshape(-1, 2 * K).astype(np.float32)


def check(pred: np.ndarray) -> None:
    if (
        pred.ndim != 2
        or pred.shape[1] != 2 * K
        or not np.isfinite(pred).all()
        or pred.min() < -1e-6
        or pred.max() > 1.000001
    ):
        raise ValueError("Invalid probability matrix")
    if np.any(np.diff(pred.reshape(-1, 2, K), axis=-1) < -1e-6):
        raise ValueError("CDF must be monotone")


@dataclass
class Panel:
    ts: np.ndarray
    x: np.ndarray
    counts: np.ndarray
    future: np.ndarray
    ids: np.ndarray
    names: np.ndarray
    ages: np.ndarray

    @classmethod
    def load(cls, db: duckdb.DuckDBPyConnection) -> "Panel":
        a = db.execute("""SELECT epoch(tick)::BIGINT AS ts,id,name,lat,lon,bikes,docks,age_s,
        coalesce(future_bikes,-1) AS fb,coalesce(future_docks,-1) AS fd FROM gold
        WHERE minute(tick)=0 ORDER BY tick,id""").fetchnumpy()
        ts = a["ts"]
        x = design(a["bikes"], a["docks"], a["lat"], a["lon"], ts)
        counts = np.column_stack((a["bikes"], a["docks"]))
        future = np.column_stack((a["fb"], a["fd"]))
        return cls(ts, x, counts, future, a["id"], a["name"], a["age_s"])

    def stations(self, ix: np.ndarray) -> list[dict]:
        return [
            {
                "id": int(self.ids[i]),
                "name": str(self.names[i]),
                "lat": float(self.x[i, 4]),
                "lon": float(self.x[i, 5]),
                "bikes": int(self.counts[i, 0]),
                "docks": int(self.counts[i, 1]),
                "age_s": int(self.ages[i]),
            }
            for i in ix
        ]


def live_x(stations: list[dict], stamp: int) -> np.ndarray:
    return design(
        *(np.array([s[k] for s in stations]) for k in ("bikes", "docks", "lat", "lon")),
        np.full(len(stations), stamp),
    )


def fit(x, y, params, trees=TREES):
    leaf, fraction = params
    return ExtraTreesRegressor(
        n_estimators=trees,
        max_features=fraction,
        min_samples_leaf=leaf,
        random_state=SEED,
        n_jobs=1,
        max_depth=22,
    ).fit(x, y)


def empirical(x: np.ndarray, y: np.ndarray, new: np.ndarray) -> np.ndarray:
    """Train-only frequencies by current inventory, weekend and four-hour band."""
    result = []
    for j in range(2):

        def groups(a, side=j):
            hour = (np.arctan2(a[:, 5], a[:, 6]) % (2 * np.pi)) * 12 / np.pi
            return (
                np.minimum(a[:, side], 16).astype(int) * 12
                + a[:, 8].astype(int) * 6
                + (np.rint(hour).astype(int) % 24) // 4
            )

        key = groups(x)
        outcomes = y[:, j * K : (j + 1) * K]
        totals = np.zeros((17 * 12, K))
        np.add.at(totals, key, outcomes)
        n = np.bincount(key, minlength=len(totals))
        # Weak smoothing keeps unseen cohorts defined.
        result.append(((totals + outcomes.mean(axis=0) * 5) / (n[:, None] + 5))[groups(new)])
    return np.column_stack(result)


def metrics(y, pred) -> dict:
    check(pred)
    events = y[:, [0, K]].ravel()
    risk = pred[:, [0, K]].ravel()
    bins = []
    for i in range(10):
        mask = np.minimum(9, (risk * 10).astype(int)) == i
        if mask.any():
            bins.append(
                {
                    "bin": i,
                    "n": int(mask.sum()),
                    "predicted": float(risk[mask].mean()),
                    "observed": float(events[mask].mean()),
                }
            )
    return {
        "cdf_mse": float(np.mean((y - pred) ** 2)),
        "brier": float(np.mean((events - risk) ** 2)),
        "average_precision": float(average_precision_score(events, risk)),
        "event_rate": float(events.mean()),
        "ece": sum(abs(b["predicted"] - b["observed"]) * b["n"] for b in bins) / len(risk),
        "calibration": bins,
    }


def day(stamp: int) -> str:
    return datetime.fromtimestamp(int(stamp), UTC).date().isoformat()


def folds(ts: np.ndarray):
    # Exclude labels reaching the next period. All stations split together.
    end = (int(ts.max()) // 86400 + 1) * 86400
    test_start = end - 21 * 86400
    if test_start - ts.min() < 45 * 86400:
        raise ValueError("Need at least 66 days of observations")
    for j in (3, 2, 1, 0):
        start = test_start - 7 * j * 86400
        stop = start + 7 * 86400 if j else end
        train = np.flatnonzero(ts + 3600 < start)
        val = np.flatnonzero((ts >= start) & (ts < stop))
        if not len(train) or len(np.unique(ts[val] // 86400)) < (7 if j else 21):
            raise ValueError("Empty evaluation day")
        yield train, val


def evaluate(panel: Panel) -> tuple[dict, np.ndarray, np.ndarray, ExtraTreesRegressor]:
    labeled = np.flatnonzero(np.all(panel.future >= 0, axis=1))
    ts = panel.ts[labeled]
    x = panel.x[labeled]
    y = cdf(panel.future[labeled])
    *splits, (train, test) = list(folds(ts))
    trials = []
    for params in GRID:
        losses = []
        for a, b in splits:
            candidate = fit(x[a], y[a], params, trees=12)
            losses.append(float(np.mean((candidate.predict(x[b]) - y[b]) ** 2)))
        trials.append(
            {
                "leaf": params[0],
                "fraction": params[1],
                "fold_scores": losses,
                "mean": float(np.mean(losses)),
            }
        )
    best = min(trials, key=lambda trial: trial["mean"])
    config = (best["leaf"], best["fraction"])
    frozen = fit(x[train], y[train], config)
    # Preserve unlabelled decision rows for the policy replay.
    ix = np.flatnonzero((panel.ts >= ts[test[0]] // 86400 * 86400) & (panel.ts <= ts[test[-1]]))
    predicted = frozen.predict(panel.x[ix])
    labeled_predictions = predicted[np.searchsorted(ix, labeled[test])]
    persist = cdf(panel.counts[labeled[test]])
    report = {
        "train_rows": len(train),
        "test_rows": len(test),
        "train_end": day(ts[train[-1]]),
        "test_start": day(ts[test[0]]),
        "test_end": day(ts[test[-1]]),
        "trials": trials,
        "best": best,
        "trees": TREES,
        "seed": SEED,
        "persistence": metrics(y[test], persist),
        "empirical": metrics(y[test], empirical(x[train], y[train], x[test])),
        "forest": metrics(y[test], labeled_predictions),
    }
    del frozen
    return report, ix, predicted, fit(x, y, config)


def export(model: ExtraTreesRegressor, path: Path) -> None:
    """Store only numeric arrays. Serving never deserializes a Python object."""
    arrays = {}
    for i, est in enumerate(model.estimators_):
        t = est.tree_
        arrays[str(i)] = np.column_stack(
            [t.children_left, t.children_right, t.feature, t.threshold, t.value[:, :, 0]]
        )
    buf = BytesIO()
    np.savez_compressed(buf, **arrays)
    atomic(path, buf.getvalue())


def predict(path: Path, x: np.ndarray) -> np.ndarray:
    result = np.zeros((len(x), 2 * K))
    with np.load(path, allow_pickle=False) as trees:
        if len(trees.files) != TREES:
            raise ValueError("Unexpected tree count")
        for key in trees.files:
            tree = trees[key]
            nodes = np.zeros(len(x), dtype=int)
            for _ in range(23):
                idx = np.flatnonzero(tree[nodes, 0] >= 0)
                if not len(idx):
                    break
                rows = tree[nodes[idx]]
                left = x[idx, rows[:, 2].astype(int)] <= rows[:, 3]
                nodes[idx] = np.where(left, rows[:, 0], rows[:, 1]).astype(int)
            else:
                raise ValueError("Invalid tree depth")
            result += tree[nodes, 4:]
    result /= TREES
    check(result)
    return result
