"""Re-solve saved cases under different fleet limits without retraining or network access."""

import argparse
import csv
import gzip
import json
from pathlib import Path

import numpy as np

from dockshift.optimize import Limits
from dockshift.replay import score_shift, summarize


def audit(root: Path, out: Path) -> None:
    r = json.loads((root / "report.json").read_bytes())
    folder = root / "runs" / r["run_id"]
    out.mkdir(parents=True, exist_ok=True)
    scenarios = {
        "default": Limits(),
        "one_crew": Limits(crews=1),
        "two_crews": Limits(crews=2),
        "six_crews": Limits(crews=6),
        "eight_crews": Limits(crews=8),
        "short_hops": Limits(radius=0.75),
        "light_load": Limits(load=2),
    }
    runs = {k: [] for k in scenarios}
    rows = []
    for i, reference in enumerate(r["replay"]["results"]):
        case = json.loads(gzip.decompress((folder / f"{i}.json.gz").read_bytes()))
        if reference["tick"] != case["tick"]:
            raise ValueError("Case alignment failure")
        for name, limits in scenarios.items():
            res = score_shift(
                case["stations"], np.asarray(case["cdf"]), np.array(case["actual"]), limits
            )
            scores = res["scores"]
            if name == "default":
                for policy, stats in scores.items():
                    for metric, value in stats.items():
                        if not np.isclose(value, reference["scores"][policy][metric]):
                            raise ValueError("Replay did not reproduce saved result")
                if i == 0:
                    sample = {
                        "tick": case["tick"],
                        "plan": res["plan"],
                        "scores": scores,
                        "stations": [
                            s | {"empty": p[0], "full": p[len(p) // 2]}
                            for s, p in zip(case["stations"], case["cdf"], strict=True)
                        ],
                    }
                    (out / "shift.json").write_text(json.dumps(sample, indent=2) + "\n")
            runs[name].append({"tick": case["tick"], "scores": scores})
            rows.append(
                {
                    "scenario": name,
                    "tick": case["tick"],
                    **res["plan"]["limits"],
                    **{
                        f"{policy}_{key}": v
                        for policy, values in scores.items()
                        for key, v in values.items()
                    },
                }
            )
    with (out / "replay.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    summary = {k: summarize(v) for k, v in runs.items()}
    meta = {key: v for key, v in r.items() if key != "replay"}
    meta["scenarios"] = summary
    meta["sources"] = json.loads((root / "bronze" / (r["manifest"] + ".json")).read_bytes())
    (out / "benchmark.json").write_text(json.dumps(meta, indent=2) + "\n")
    for key, v in summary.items():
        print(key, v["wins"], round(v["improvement"], 3), np.round(v["ci95"], 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path("state"))
    parser.add_argument("--output", type=Path, default=Path("docs"))
    args = parser.parse_args()
    audit(args.state, args.output)
