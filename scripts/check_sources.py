"""Make a read-only catalog and feed check without requiring an open system."""

import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from dockshift.bronze import CATALOG, fetch, resources, snapshot
from dockshift.feed import read_live

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    with httpx.Client() as client:
        files = resources(json.loads(fetch(client, CATALOG, root).read_bytes()))
    status, _ = read_live(*snapshot(root), int(time.time()))
    print([f["month"] for f in files], status)
    if status["total"] < 50 or time.time() > status["expires"] + 300:
        raise RuntimeError("The operator feed is incomplete or delayed")
