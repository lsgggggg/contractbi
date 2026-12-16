"""Portable test setup. Native runtime state uses a short, private temp path."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from openbi.runtime import isolated


@pytest.fixture(scope="session", autouse=True)
def test_runtime_environment(tmp_path_factory):
    external = tmp_path_factory.mktemp("runtime")
    # Unix-domain socket path lengths vary by OS. On macOS the external
    # checkout volume may also have ownership disabled.
    system_temp = Path("/tmp").resolve()
    with TemporaryDirectory(prefix="cbi-", dir=system_temp) as path, pytest.MonkeyPatch.context() as env:
        parent = Path(path)
        data = parent / "rt"
        data.mkdir(mode=0o700)
        policy = {
            "format_version": 1, "enabled": True, "data_volume": str(data),
            "expected_device": data.stat().st_dev,
            "minimum_data_free_bytes": isolated.MIN_FREE_BYTES,
            "minimum_work_free_bytes": 0,
            "isolated_runtime_root": {
                "enabled": True, "root": str(data),
                "maximum_bytes": isolated.MAX_BYTES,
                "minimum_free_bytes": isolated.MIN_FREE_BYTES,
            },
        }
        filename = external / "policy.json"
        filename.write_text(json.dumps(policy), encoding="utf-8")
        env.setenv("OPENBI_CONSTRUCTION_POLICY_FILE", str(filename))
        env.setenv(isolated.ROOT_ENV, str(data))
        env.setenv("OPENBI_RUN_DIR", str(external.parent))
        env.setenv("OPENBI_EVIDENCE_DIR", str(external))
        yield
