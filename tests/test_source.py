import json

import httpx
import pytest
from pydantic import ValidationError

from dockshift.bronze import CATALOG, fetch, resources, verify
from dockshift.feed import Status, read_live


@pytest.mark.parametrize("status,n", [(503, 4), (429, 4), (404, 1)])
def test_bounded_retries(monkeypatch, tmp_path, status, n):
    calls = []
    monkeypatch.setattr("dockshift.bronze.time.sleep", lambda _: None)

    def fail(request):
        calls.append(request)
        return httpx.Response(status)

    with (
        httpx.Client(transport=httpx.MockTransport(fail)) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        fetch(client, CATALOG, tmp_path)
    assert len(calls) == n and not list(tmp_path.iterdir())


def test_repair_and_schema_rejection(monkeypatch, tmp_path):
    delays = []
    monkeypatch.setattr("dockshift.bronze.time.sleep", delays.append)

    def respond(request):
        if not delays:
            raise httpx.ReadTimeout("interrupted")
        return httpx.Response(200, json={"success": True})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        path = fetch(client, CATALOG, tmp_path)
        original = path.read_bytes()
        path.write_bytes(b"broken")
        assert fetch(client, CATALOG, tmp_path).read_bytes() == original
        with pytest.raises(ValueError, match="schema"):
            fetch(client, CATALOG, tmp_path, csv=True)
    assert delays == [1] and len(list(tmp_path.iterdir())) == 1


def test_gap_and_host_validation():
    urls = [
        f"https://data.smartdublin.ie/dataset/abc/resource/def/download/dublin-bikes_station_status_0{n}2025.csv"
        for n in (1, 2, 3)
    ]
    catalog = {"success": True, "result": {"resources": [{"url": url} for url in urls]}}
    assert len(resources(catalog, "2025-03")) == 3
    catalog["result"]["resources"][1]["url"] = urls[1].replace(".ie", ".ie.example")
    with pytest.raises(ValueError, match="consecutive"):
        resources(catalog)


def test_corrupt_bronze(recorded):
    verify(recorded)[0].write_bytes(b"broken")
    with pytest.raises(ValueError, match="Corrupt"):
        verify(recorded)
    recorded.write_text("[]")
    with pytest.raises(ValueError, match="manifest"):
        verify(recorded)


def test_gbfs_freshness(tmp_path):
    def write(name, entries):
        p = tmp_path / name
        p.write_text(
            json.dumps({"version": "2.3", "last_updated": 10000, "data": {"stations": entries}})
        )
        return p

    details = [
        dict(station_id=str(i), lat=53.33, lon=-6.25, name=str(i), capacity=20)
        for i in range(1, 54)
    ]
    rows = [
        dict(
            station_id=s["station_id"],
            last_reported=9999,
            num_bikes_available=8,
            num_docks_available=12,
            is_installed=True,
            is_renting=True,
            is_returning=True,
        )
        for s in details
    ]
    rows[0]["is_returning"] = False
    rows[1]["last_reported"] = 8000
    rows[2]["num_bikes_available"] = 9
    info = write("info", details)
    status = write("status", rows)
    stats, accepted = read_live(info, status, 10001)
    assert stats["ready"] and len(accepted) == 50
    assert stats["closed"] == stats["stale"] == stats["invalid"] == 1
    assert not read_live(info, status, 10301)[0]["ready"]
    with pytest.raises(ValidationError):
        Status.model_validate(rows[0] | {"num_bikes_available": "8"})
    with pytest.raises(ValueError, match="Duplicate"):
        read_live(info, write("dup", rows + rows), 10001)
