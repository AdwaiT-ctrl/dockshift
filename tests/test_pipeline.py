import asyncio
import hashlib
import json
import sqlite3
import time

import duckdb
import httpx
import pytest
from filelock import FileLock, Timeout

from dockshift import pipeline
from dockshift.api import app
from dockshift.bronze import encode, verify
from dockshift.model import Panel, folds
from dockshift.warehouse import build


def get(path):
    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.get(path)

    return asyncio.run(request())


def test_time_contract_and_rollback(recorded):
    with duckdb.connect() as db:
        q = build(db, recorded)
        assert q["source_rows"] == 85516 and q["quarantined"] > 0
        assert db.sql("select count(*) from gold where age_s not between 0 and 600").fetchone() == (
            0,
        )
        n = db.sql("""select count(*) from gold g left join panel f on g.id=f.id and
                    f.tick=g.tick+interval '60 minutes' where g.future_bikes is not null
                    and g.future_bikes is distinct from f.bikes""").fetchone()
        assert n == (0,)
        panel = Panel.load(db)
        valid = panel.ts[panel.future[:, 0] >= 0]
        for a, b in folds(valid):
            assert max(valid[a]) + 3600 < min(valid[b])
        before = db.sql("select count(*) from gold").fetchone()
        files = json.loads(recorded.read_bytes())
        raw = verify(recorded)[0].read_bytes()
        duplicate = raw + raw.splitlines()[1] + b"\n"
        sha = hashlib.sha256(duplicate).hexdigest()
        (recorded.parent / (sha + ".csv")).write_bytes(duplicate)
        files[0]["sha256"] = sha
        payload = encode(files)
        bad = recorded.parent / ("manifest-" + hashlib.sha256(payload).hexdigest() + ".json")
        bad.write_bytes(payload)
        with pytest.raises(ValueError, match="Duplicate"):
            build(db, bad)
        assert db.sql("SELECT count(*) FROM silver").fetchone() == (q["source_rows"],)
        assert before == db.sql("select count(*) from gold").fetchone()


def test_end_to_end(recorded, tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKSHIFT_STATE", str(tmp_path))
    assert get("/health").status_code == 503
    assert get("/").status_code == 200
    r = pipeline.train(tmp_path, manifest=recorded)
    assert pipeline.train(tmp_path, manifest=recorded) == json.loads(json.dumps(r))
    ev = r["evaluation"]
    assert ev["test_start"] == "2026-06-10"
    assert len(ev["trials"]) == 3 and ev["forest"]["brier"] < ev["persistence"]["brier"]
    assert r["replay"]["shifts"] >= 70
    with sqlite3.connect(tmp_path / "mlflow.db") as db:
        assert db.execute("select count(*) from runs where status='FINISHED'").fetchone() == (1,)
        assert db.execute("select value from metrics where key='forest_brier'").fetchone()[
            0
        ] == pytest.approx(ev["forest"]["brier"])
    assert get("/v1/report").json()["run_id"] == r["run_id"]
    assert get("/v1/plan?mode=live").status_code == 503
    assert get("/v1/plan?crews=20").status_code == 422
    assert get("/v1/plan?shift=100").status_code == 404
    assert get("/v1/plan?crews=0").json()["plan"]["moves"] == []
    res = get("/v1/plan?shift=0").json()
    assert res["scores"] == r["replay"]["results"][0]["scores"]
    assert 0 < len(res["plan"]["moves"]) <= 4
    live = {"run_id": r["run_id"], "status": {"ready": True, "expires": time.time() - 1}}
    (tmp_path / "live.json").write_text(json.dumps(live))
    assert get("/v1/plan?mode=live").status_code == 503
    verify(recorded)[0].write_bytes(b"invalid")
    with pytest.raises(ValueError, match="Corrupt"):
        pipeline.train(tmp_path, manifest=recorded)
    assert get("/health").json()["run_id"] == r["run_id"]


def test_writer_lock(tmp_path):
    with FileLock(tmp_path / "writer.lock"), pytest.raises(Timeout):
        pipeline.train(tmp_path)


def test_live_solve_and_version_guard(tmp_path, monkeypatch):
    """Project real recorded station states into the GBFS contract for a controlled clock."""
    from datetime import datetime
    from pathlib import Path

    import numpy as np

    from dockshift.model import cdf, design, export, fit

    sample = json.loads((Path(__file__).parents[1] / "docs/shift.json").read_text())
    stamp = int(datetime.fromisoformat(sample["tick"]).timestamp())
    items = sample["stations"]
    valid = [s for s in items if s["age_s"] <= 600]

    def feed(key, rows):
        path = tmp_path / (key + ".json")
        path.write_bytes(
            encode({"version": "2.3", "last_updated": stamp, "data": {"stations": rows}})
        )
        return path

    info = feed(
        "info",
        [
            dict(
                station_id=str(s["id"]),
                lat=s["lat"],
                lon=s["lon"],
                name=s["name"],
                capacity=s["bikes"] + s["docks"],
            )
            for s in valid
        ],
    )
    rows = [
        dict(
            station_id=str(s["id"]),
            last_reported=stamp - s["age_s"],
            num_bikes_available=s["bikes"],
            num_docks_available=s["docks"],
            is_installed=True,
            is_renting=True,
            is_returning=True,
        )
        for s in valid
    ]
    status = feed("status", rows)
    monkeypatch.setattr(pipeline.bronze, "snapshot", lambda _: (info, status))
    monkeypatch.setenv("DOCKSHIFT_STATE", str(tmp_path))
    monkeypatch.setattr(time, "time", lambda: stamp + 1)
    x = design(
        *(np.asarray([s[k] for s in valid]) for k in ("bikes", "docks", "lat", "lon")),
        np.full(len(valid), stamp),
    )
    y = cdf(np.asarray([(s["bikes"], s["docks"]) for s in valid]))
    model = fit(x, y, (16, 1.0))
    path = tmp_path / "runs" / "one" / "forest.npz"
    export(model, path)
    (tmp_path / "report.json").write_bytes(
        encode({"run_id": "one", "model_sha256": pipeline.digest(path)})
    )
    assert pipeline.live(tmp_path)["ready"]
    response = get("/v1/plan?mode=live")
    assert response.status_code == 200 and "scores" not in response.json()
    assert all("future_bikes" not in s for s in response.json()["stations"])
    (tmp_path / "report.json").write_bytes(encode({"run_id": "two"}))
    assert get("/v1/plan?mode=live").status_code == 503
