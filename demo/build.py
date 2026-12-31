"""Create a static, run-scoped bundle from an evaluated DockShift release."""

import gzip
import json
import shutil
from datetime import datetime
from pathlib import Path

import numpy as np

from dockshift.bronze import digest, encode
from dockshift.model import TREES, check, live_x, predict

WEB = Path("src/dockshift/web")
DEMO = Path("demo")
HIGHS = DEMO / "node_modules/highs"


def export_forest(source: Path, target: Path) -> None:
    # Keep exact thresholds and leaf values. Interior-node distributions are unused.
    with np.load(source, allow_pickle=False) as forest:
        if len(forest.files) != TREES or TREES != 24:
            raise ValueError("Unexpected tree count")
        starts = np.zeros(TREES, dtype="<f8")
        parts = []
        offset = TREES
        for i in range(TREES):
            tree = forest[str(i)].astype("<f8")
            if tree.shape[1] != 20 or not np.isfinite(tree).all():
                raise ValueError("Unexpected forest layout")
            tree[tree[:, 0] >= 0, 4:] = 0
            starts[i] = offset
            parts.append(tree.tobytes())
            offset += tree.size
    target.write_bytes(gzip.compress(starts.tobytes() + b"".join(parts), compresslevel=5, mtime=0))


def build(root: Path, output: Path) -> None:
    report = json.loads((root / "report.json").read_bytes())
    run_id = report["run_id"]
    if len(run_id) != 32 or any(c not in "0123456789abcdef" for c in run_id):
        raise ValueError("Invalid release name")
    source = root / "runs" / run_id
    if report != json.loads((source / "report.json").read_bytes()):
        raise ValueError("Inconsistent release")
    forest = source / "forest.npz"
    if digest(forest) != report["model_sha256"]:
        raise ValueError("Model digest mismatch")
    output.mkdir(parents=True, exist_ok=True)
    release = output / run_id
    release.mkdir(exist_ok=True)
    export_forest(forest, release / "forest.bin")
    report["browser_model_sha256"] = digest(release / "forest.bin")
    for i, row in enumerate(report["replay"]["results"]):
        case = json.loads(gzip.decompress((source / f"{i}.json.gz").read_bytes()))
        if case["tick"] != row["tick"]:
            raise ValueError("Shift timestamp mismatch")
        check(np.asarray(case["cdf"]))
        (release / f"{i}.json").write_bytes(encode(case))
        if i == 0:
            # Verify the live model separately from the frozen held-out predictions.
            stamp = int(datetime.fromisoformat(case["tick"]).timestamp())
            reference = predict(forest, live_x(case["stations"], stamp))
            Path("build").mkdir(exist_ok=True)
            Path("build/reference.json").write_bytes(encode(reference.tolist()))
    (output / "report.json").write_bytes(encode(report))
    for name in ("style.css", "app.js"):
        shutil.copyfile(WEB / name, output / name)
    for name in ("client.js", "worker.mjs", "solver.mjs", "live.mjs"):
        shutil.copyfile(DEMO / name, output / name)
    for name in ("highs.mjs", "highs.wasm"):
        shutil.copyfile(HIGHS / "build" / name, output / name)
    shutil.copyfile(HIGHS / "LICENSE", output / "highs-license.txt")
    html = (WEB / "index.html").read_text().replace("/assets/", "./")
    html = html.replace(
        '<script defer src="./app.js">',
        '<script defer src="./client.js"></script><script defer src="./app.js">',
    )
    html = html.replace('href="/v1/report"', 'href="./report.json"')
    html = html.replace(
        'href="/docs">API docs', 'href="https://github.com/AdwaiT-ctrl/dockshift">Source code'
    )
    html = html.replace("Connecting to the local worker…", "Loading the dispatch planner…")
    html = html.replace(
        "No work orders are sent.",
        'No work orders are sent. · <a href="./highs-license.txt">HiGHS license</a>',
    )
    if 'href="/' in html or 'src="/' in html or 'src="./client.js"' not in html:
        raise ValueError("Unexpected app links")
    (output / "index.html").write_text(html)


if __name__ == "__main__":
    build(Path("state"), Path("dist"))
