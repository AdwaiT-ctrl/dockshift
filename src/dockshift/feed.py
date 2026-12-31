"""Strict GBFS 2.x service and freshness contract. Additional operator metadata is allowed."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

MAX_AGE = 900
MIN_STATIONS = 50
Count = Annotated[int, Field(ge=0, le=150)]


class Station(BaseModel):
    model_config = ConfigDict(strict=True)
    station_id: str = Field(pattern=r"^[1-9][0-9]{0,5}$")


class Info(Station):
    name: str = Field(min_length=1, max_length=160)
    lat: float = Field(gt=53.2, lt=53.5)
    lon: float = Field(gt=-6.5, lt=-6.0)
    capacity: int = Field(gt=0, le=150)


class Status(Station):
    num_bikes_available: Count
    num_docks_available: Count
    last_reported: int = Field(ge=0)
    is_installed: bool
    is_renting: bool
    is_returning: bool


def stations(path: Path, schema: type[Station]) -> tuple[int, dict]:
    obj = json.loads(path.read_bytes())
    stamp = obj["last_updated"]
    if not obj["version"].startswith("2.") or type(stamp) is not int:
        raise ValueError("Expected GBFS v2 epoch timestamp")
    rows = {}
    for item in obj["data"]["stations"]:
        record = schema.model_validate(item)
        if record.station_id in rows:
            raise ValueError("Duplicate GBFS station")
        rows[record.station_id] = record
    if not rows:
        raise ValueError("Empty GBFS feed")
    return stamp, rows


def read_live(info: Path, status: Path, now: int) -> tuple[dict, list[dict]]:
    _, details = stations(info, Info)
    stamp, rows = stations(status, Status)
    if stamp > now + 60:
        raise ValueError("Future GBFS timestamp")
    stats = {
        "as_of": datetime.fromtimestamp(stamp, UTC).isoformat(),
        "total": len(rows),
        "closed": 0,
        "stale": 0,
        "invalid": 0,
    }
    valid = []
    for key, r in rows.items():
        if not (r.is_installed and r.is_renting and r.is_returning):
            stats["closed"] += 1
            continue
        if not -60 <= stamp - r.last_reported <= MAX_AGE - 300:
            stats["stale"] += 1
            continue
        b, d = r.num_bikes_available, r.num_docks_available
        s = details.get(key)
        if not s or not 0 < b + d <= s.capacity:
            stats["invalid"] += 1
            continue
        valid.append(
            {
                "id": int(key),
                "name": s.name,
                "lat": s.lat,
                "lon": s.lon,
                "bikes": b,
                "docks": d,
                "age_s": max(0, stamp - r.last_reported),
            }
        )
    stats["eligible"] = len(valid)
    stats["expires"] = min(
        stamp + 300, min((stamp - r["age_s"] + MAX_AGE for r in valid), default=stamp + 300)
    )
    stats["ready"] = len(valid) >= MIN_STATIONS and now <= stats["expires"]
    return stats, sorted(valid, key=lambda row: row["id"])
