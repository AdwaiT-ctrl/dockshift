"""Verify published claims against per-shift scores without fetching any source."""

import csv
import json
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pytest

from dockshift.replay import summarize

DOCS = Path(__file__).parents[1] / "docs"


def test_published_sensitivity():
    report = json.loads((DOCS / "benchmark.json").read_bytes())
    with (DOCS / "replay.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert {r["scenario"] for r in rows} == set(report["scenarios"])
    for name, summary in report["scenarios"].items():
        subset = [r for r in rows if r["scenario"] == name]
        assert len(subset) == len({r["tick"] for r in subset}) == summary["shifts"]
        rebuilt = []
        for row in subset:
            scores = {policy: {"cost": float(row[policy + "_cost"])} for policy in summary["mean"]}
            assert all(s["cost"] >= scores["oracle"]["cost"] - 1e-6 for s in scores.values())
            rebuilt.append({"tick": row["tick"], "scores": scores})
        actual = summarize(rebuilt)
        assert actual["wins"] == summary["wins"]
        assert actual["improvement"] == pytest.approx(summary["improvement"])
        np.testing.assert_allclose(actual["ci95"], summary["ci95"])


def test_transfer_preview():
    root = ElementTree.parse(DOCS / "dispatch.svg").getroot()
    shift = json.loads((DOCS / "shift.json").read_bytes())
    moves = shift["plan"]["moves"]
    stations = {s["id"]: s for s in shift["stations"]}
    assert (
        len(root.findall(".//{http://www.w3.org/2000/svg}circle")) == len(stations) + len(moves) * 2
    )
    ids = set()
    for m in moves:
        assert stations[m["from_id"]]["bikes"] >= m["bikes"] + 2
        assert stations[m["to_id"]]["docks"] >= m["bikes"] + 2
        assert 1 <= m["bikes"] <= shift["plan"]["limits"]["load"]
        assert m["km"] <= shift["plan"]["limits"]["radius"]
        ids.update([m["from_id"], m["to_id"]])
    assert len(ids) == len(moves) * 2
