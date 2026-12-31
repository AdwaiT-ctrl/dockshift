"""Content-addressed downloads from Smart Dublin and the operator's GBFS feeds."""

import hashlib
import json
import logging
import os
import re
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

LOG = logging.getLogger(__name__)
CATALOG = "https://data.smartdublin.ie/api/3/action/package_show?id=dublinbikes-api"
GBFS = "https://api.cyclocity.fr/contracts/dublin/gbfs/"
HEADER = "system_id,last_reported,station_id,num_bikes_available,num_docks_available,is_installed,is_renting,is_returning,name,short_name,address,lat,lon,region_id,capacity"


def encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def fetch(client: httpx.Client, url: str, folder: Path, *, csv: bool = False) -> Path:
    folder.mkdir(exist_ok=True, parents=True)
    for attempt in range(4):
        wait = 2**attempt
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            tmp = Path(f.name)
        try:
            with client.stream("GET", url, timeout=httpx.Timeout(60, connect=10)) as r:
                r.raise_for_status()
                with tmp.open("wb") as out:
                    for chunk in r.iter_bytes(131072):
                        if out.tell() + len(chunk) > (180_000_000 if csv else 4_000_000):
                            raise ValueError("Response exceeds size limit")
                        out.write(chunk)
                    out.flush()
                    os.fsync(out.fileno())
            if csv:
                with tmp.open("rb") as stream:
                    if stream.readline(4096).decode().strip().replace('"', "") != HEADER:
                        raise ValueError("Unexpected Dublin station schema")
            elif not isinstance(json.loads(tmp.read_bytes()), dict):
                raise ValueError("Expected JSON object")
            key = digest(tmp)
            path = folder / (key + (".csv" if csv else ".json"))
            if not path.exists() or digest(path) != key:
                os.replace(tmp, path)
            LOG.info("captured %s bytes=%d hash=%s", url, path.stat().st_size, key[:12])
            return path
        except httpx.HTTPStatusError as exc:
            if attempt == 3 or (
                exc.response.status_code not in (408, 429) and exc.response.status_code < 500
            ):
                raise
            hint = exc.response.headers.get("Retry-After", "")
            if hint.isdecimal():
                wait = min(60, max(wait, int(hint)))
        except httpx.TransportError:
            if attempt == 3:
                raise
        finally:
            tmp.unlink(missing_ok=True)
        LOG.warning("retry %s in %ds", url, wait)
        time.sleep(wait)
    raise RuntimeError("Download attempts exhausted")


def resources(catalog: dict, end: str | None = None) -> list[dict]:
    if catalog.get("success") is not True:
        raise ValueError("Catalog unavailable")
    selected = {}
    for item in catalog["result"]["resources"]:
        url = item["url"]
        match = re.fullmatch(
            r"https://data\.smartdublin\.ie/dataset/[\da-f-]+/resource/[\da-f-]+/download/dublin-bikes_station_status_(\d{2})(\d{4})\.csv",
            url,
        )
        if not match:
            continue
        m, y = map(int, match.groups())
        date = datetime(y, m, 1)
        if date >= datetime.now(UTC).replace(
            tzinfo=None, day=1, hour=0, minute=0, second=0, microsecond=0
        ):
            continue
        key = 12 * y + m
        if key in selected:
            raise ValueError("Ambiguous archive month")
        selected[key] = {
            "month": date.strftime("%Y-%m"),
            "url": url,
            "modified": item.get("last_modified"),
        }
    if not selected:
        raise ValueError("No station archives found")
    last = max(selected)
    if end:
        target = datetime.strptime(end, "%Y-%m")
        last = target.year * 12 + target.month
    if not all(n in selected for n in range(last - 2, last + 1)):
        raise ValueError("Need three consecutive monthly station archives")
    return [selected[n] for n in range(last - 2, last + 1)]


def archives(root: Path, end: str | None = None, *, force: bool = False) -> Path:
    folder = root / "bronze"
    with httpx.Client() as client:
        catalog = fetch(client, CATALOG, folder)
        files = resources(json.loads(catalog.read_bytes()), end)
        for item in files:
            ref = folder / (item["month"] + ".json")
            cached = json.loads(ref.read_bytes()) if ref.is_file() else {}
            if not force and item["modified"] and cached.get("resource") == item:
                path = folder / (cached["sha256"] + ".csv")
                if path.exists() and digest(path) == cached["sha256"]:
                    item["sha256"] = path.stem
                    continue
            path = fetch(client, item["url"], folder, csv=True)
            atomic(ref, encode({"resource": item, "sha256": path.stem}))
            item["sha256"] = path.stem
    meta = encode(files)
    manifest = folder / ("manifest-" + hashlib.sha256(meta).hexdigest() + ".json")
    atomic(manifest, meta)
    return manifest


def verify(manifest: Path) -> list[Path]:
    if manifest.stem != "manifest-" + digest(manifest):
        raise ValueError("Invalid archive manifest")
    paths = []
    for item in json.loads(manifest.read_bytes()):
        sha = item["sha256"]
        if not re.fullmatch("[a-f0-9]{64}", sha):
            raise ValueError("Malformed hash")
        path = manifest.parent / (sha + ".csv")
        if digest(path) != sha:
            raise ValueError("Corrupt Bronze observation file")
        paths.append(path)
    if not paths:
        raise ValueError("Empty snapshot")
    return paths


def snapshot(root: Path) -> tuple[Path, Path]:
    with httpx.Client() as client:
        folder = root / "bronze" / "gbfs"
        info = fetch(client, GBFS + "station_information.json", folder)
        status = fetch(client, GBFS + "station_status.json", folder)
    return info, status
