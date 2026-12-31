"""One-writer local orchestration with immutable releases and MLflow lineage."""

import gzip
import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import mlflow
import numpy as np
from filelock import FileLock

from . import bronze
from .bronze import atomic, digest, encode
from .feed import read_live
from .model import FEATURES, Panel, evaluate, export, live_x, predict
from .replay import replay
from .warehouse import build

LOG = logging.getLogger(__name__)


def revision() -> str:
    folder = Path(__file__).parent
    files = sorted(folder.glob("*.py")) + sorted(folder.glob("sql/*.sql"))
    return hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()


def track(root: Path, report: dict) -> str:
    mlflow.set_tracking_uri(f"sqlite:///{root.resolve() / 'mlflow.db'}")
    mlflow.set_experiment("dockshift")
    ev = report["evaluation"]
    sim = report["replay"]
    with mlflow.start_run(run_name=ev["test_end"]) as run:
        mlflow.log_params(
            {
                "manifest": report["manifest"],
                "revision": report["revision"],
                "test_start": ev["test_start"],
                "test_end": ev["test_end"],
                "seed": ev["seed"],
                "features": ",".join(FEATURES),
                "trees": ev["trees"],
                "leaf": ev["best"]["leaf"],
                "fraction": ev["best"]["fraction"],
                "artifact_sha256": report["model_sha256"],
            }
        )
        for i, trial in enumerate(ev["trials"]):
            mlflow.log_metric("validation_cdf_mse", trial["mean"], step=i)
        for k in ("persistence", "empirical", "forest"):
            mlflow.log_metrics({f"{k}_{m}": v for m, v in ev[k].items() if m != "calibration"})
        for policy, values in sim["mean"].items():
            mlflow.log_metrics({f"{policy}_{k}": v for k, v in values.items()})
        mlflow.log_metrics(
            {
                "cost_improvement": sim["improvement"],
                "cost_ci_low": sim["ci95"][0],
                "cost_ci_high": sim["ci95"][1],
                "win_rate": sim["wins"] / sim["shifts"],
            }
        )
        return run.info.run_id


def train(
    root: Path, *, end: str | None = None, manifest: Path | None = None, force: bool = False
) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(root / "writer.lock", timeout=0):
        source = manifest or bronze.archives(root, end, force=force)
        bronze.verify(source)
        rev = revision()
        pub = root / "report.json"
        if (
            not force
            and pub.exists()
            and (root / "mlflow.db").exists()
            and (root / "dock.duckdb").exists()
        ):
            try:
                old = json.loads(pub.read_bytes())
                folder = root / "runs" / old["run_id"]
                if (
                    old["manifest"] == source.stem
                    and old["revision"] == rev
                    and digest(folder / "forest.npz") == old["model_sha256"]
                    and all(
                        (folder / f"{i}.json.gz").exists() for i in range(old["replay"]["shifts"])
                    )
                ):
                    return old
            except (FileNotFoundError, KeyError, json.JSONDecodeError):
                LOG.warning("Rebuilding incomplete publication")
        with duckdb.connect(
            str(root / "dock.duckdb"), config={"threads": 2, "memory_limit": "450MB"}
        ) as db:
            quality = build(db, source)
            LOG.info("quality %s", quality)
            panel = Panel.load(db)
        evaluation, ix, pr, model = evaluate(panel)
        LOG.info(
            "held-out scores %s",
            {k: evaluation[k]["brier"] for k in ("forest", "empirical", "persistence")},
        )
        sim, cases = replay(panel, ix, pr)
        staging = root / "candidate.npz"
        export(model, staging)
        np.testing.assert_allclose(
            predict(staging, panel.x[-512:]), model.predict(panel.x[-512:]), atol=1e-9
        )
        report = {
            "evaluation": evaluation,
            "quality": quality,
            "replay": sim,
            "manifest": source.stem,
            "revision": rev,
            "generated_at": datetime.now(UTC).isoformat(),
            "model_sha256": digest(staging),
            "attribution": "Dublin City Council, Smart Dublin and JCDecaux · CC BY",
        }
        encode(report)
        report["run_id"] = track(root, report)
        folder = root / "runs" / report["run_id"]
        folder.mkdir(parents=True)
        staging.replace(folder / "forest.npz")
        for i, case in enumerate(cases):
            atomic(folder / f"{i}.json.gz", gzip.compress(encode(case), compresslevel=4, mtime=0))
        atomic(folder / "report.json", encode(report))
        atomic(pub, encode(report))
        LOG.info("published %s, %d shifts", report["run_id"], sim["shifts"])
        return report


def live(root: Path) -> dict:
    with FileLock(root / "writer.lock", timeout=0):
        report = json.loads((root / "report.json").read_bytes())
        info, status = bronze.snapshot(root)
        stats, stations = read_live(info, status, int(time.time()))
        case = {
            "run_id": report["run_id"],
            "tick": stats["as_of"],
            "status": stats,
            "sources": [info.stem, status.stem],
        }
        if stats["ready"]:
            model_file = root / "runs" / report["run_id"] / "forest.npz"
            if digest(model_file) != report["model_sha256"]:
                raise ValueError("Corrupt forest")
            stamp = int(datetime.fromisoformat(case["tick"]).timestamp())
            case.update(
                stations=stations, cdf=predict(model_file, live_x(stations, stamp)).tolist()
            )
        atomic(root / "live.json", encode(case))
        for path in info.parent.glob("*.json"):
            if time.time() - path.stat().st_mtime > 7 * 86400 and path not in (info, status):
                path.unlink(missing_ok=True)
        return stats


def schedule(root: Path) -> None:
    next_train = 0.0
    while True:
        if time.monotonic() >= next_train:
            try:
                train(root)
                next_train = time.monotonic() + 86400
            except Exception:
                LOG.exception("Training failed. Retaining last complete release.")
                next_train = time.monotonic() + 600
        if (root / "report.json").exists():
            try:
                LOG.info("live coverage %s", live(root))
            except Exception:
                LOG.exception("Snapshot failed. The API enforces expiry.")
        time.sleep(120)
