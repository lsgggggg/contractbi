"""Check that public registries contain the complete intended contract surface."""
import hashlib
import json
from pathlib import Path

from contracts.models.registry import AUX_NAMES, ROOT_NAMES

ROOT = Path(__file__).resolve().parents[3]


def test_generated_registry_is_complete():
    generated = json.loads((ROOT / "generated/manifest.json").read_text())
    auxiliary = json.loads((ROOT / "contracts/auxiliary/index.json").read_text())
    assert generated["root_count"] == len(ROOT_NAMES)
    assert generated["aux_count"] == auxiliary["type_count"] == len(AUX_NAMES)
    assert generated["type_count"] == len(ROOT_NAMES) + len(AUX_NAMES)
    assert sorted(row["name"] for row in generated["schemas"] if row["group"] == "ROOT") == sorted(ROOT_NAMES)
    assert sorted(row["type"] for row in auxiliary["types"]) == sorted(AUX_NAMES)
    assert sorted(row["name"] for row in generated["schemas"] if row["group"] == "AUX") == sorted(AUX_NAMES)
    for row in generated["files"]:
        assert hashlib.sha256((ROOT / row["path"]).read_bytes()).hexdigest() == row["sha256"], row["path"]
