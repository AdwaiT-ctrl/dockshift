import gzip
import hashlib
import os
from pathlib import Path

import pytest

from dockshift.bronze import encode

os.environ["MLFLOW_ENABLE_TELEMETRY"] = "false"
os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"


@pytest.fixture
def recorded(tmp_path):
    files = []
    for f in sorted(Path(__file__).with_name("fixtures").glob("*.csv.gz")):
        raw = gzip.decompress(f.read_bytes())
        key = hashlib.sha256(raw).hexdigest()
        (tmp_path / (key + ".csv")).write_bytes(raw)
        files.append({"month": f.name[:7], "sha256": key})
    payload = encode(files)
    manifest = tmp_path / ("manifest-" + hashlib.sha256(payload).hexdigest() + ".json")
    manifest.write_bytes(payload)
    return manifest
