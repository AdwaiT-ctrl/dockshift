"""Stateless scenario solving against immutable releases. No execution endpoint."""

import gzip
import json
import os
import time
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .model import K
from .optimize import Limits, plan
from .replay import score_shift

app = FastAPI(
    title="DockShift",
    version="1.0.0",
    description="Dublin bike-share decisions. No external dispatch. Data from Smart Dublin and JCDecaux.",
)
WEB = Path(__file__).parent / "web"
app.mount("/assets", StaticFiles(directory=WEB), name="assets")
slots = BoundedSemaphore(2)


def root() -> Path:
    return Path(os.environ.get("DOCKSHIFT_STATE", "state"))


def report() -> dict:
    try:
        return json.loads((root() / "report.json").read_bytes())
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "No complete training run available") from exc


def current(r: dict) -> dict:
    try:
        data = json.loads((root() / "live.json").read_bytes())
        status = data["status"]
        status["ready"] = bool(
            status["ready"] and data["run_id"] == r["run_id"] and time.time() <= status["expires"]
        )
        return data
    except (OSError, ValueError, KeyError):
        return {"status": {"ready": False, "eligible": 0, "total": 0}}


@app.middleware("http")
async def headers(request, call_next):
    resp = await call_next(request)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path == "/":
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"
        )
    return resp


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(WEB / "index.html")


@app.get("/health")
def health():
    r = report()
    return {"ready": True, "run_id": r["run_id"], "live": current(r)["status"]}


@app.get("/v1/report")
def results():
    r = report()
    return {**r, "live": current(r)["status"]}


@app.get("/v1/plan")
def scenario(
    mode: Literal["replay", "live"] = "replay",
    shift: int = Query(0, ge=0),
    crews: int = Query(4, ge=0, le=8),
    load: int = Query(5, ge=1, le=5),
    radius: float = Query(1.5, ge=0.25, le=3),
):
    r = report()
    if mode == "live":
        case = current(r)
        if not case["status"]["ready"]:
            raise HTTPException(503, "Insufficient fresh stations. Live assignments withheld.")
    else:
        if shift >= r["replay"]["shifts"]:
            raise HTTPException(404, "Unknown replay shift")
        path = root() / "runs" / r["run_id"] / f"{shift}.json.gz"
        try:
            case = json.loads(gzip.decompress(path.read_bytes()))
        except (OSError, ValueError, EOFError) as exc:
            raise HTTPException(503, "Replay unavailable") from exc
    limits = Limits(crews, load, radius)
    pred = np.asarray(case["cdf"])
    stations = case["stations"]
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "All solvers busy", headers={"Retry-After": "1"})
    try:
        result = (
            score_shift(stations, pred, np.array(case["actual"]), limits)
            if mode == "replay"
            else {"plan": plan(stations, pred, limits)}
        )
    except RuntimeError as exc:
        raise HTTPException(503, "Solver failed to certify an assignment") from exc
    finally:
        slots.release()
    if mode == "live" and time.time() > case["status"]["expires"]:
        raise HTTPException(503, "Feed expired during solve")
    for i, s in enumerate(stations):
        s.update(empty=float(pred[i, 0]), full=float(pred[i, K]))
        if mode == "replay":
            s.update(future_bikes=case["actual"][i][0], future_docks=case["actual"][i][1])
    return {
        **result,
        "mode": mode,
        "tick": case["tick"],
        "run_id": r["run_id"],
        "expires": case.get("status", {}).get("expires"),
        "stations": stations,
    }
