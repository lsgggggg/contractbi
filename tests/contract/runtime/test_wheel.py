"""Exercise the actual distribution from the same builder used for releases."""
import hashlib
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.build_wheel import build
from scripts.verify_wheel import install_and_serve, verify_members

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def built_wheel(tmp_path_factory):
    root = tmp_path_factory.mktemp("wheel")
    web = root / "static"
    subprocess.run(["pnpm", "--dir", "web", "exec", "vite", "build", "--outDir", str(web)],
                   cwd=ROOT, check=True, timeout=120)
    build(root / "first", web)
    return next((root / "first").glob("contractbi-*.whl")), web


def test_wheel_members_and_hashes(built_wheel):
    verify_members(built_wheel[0])


def test_repeatable_wheel(built_wheel, tmp_path):
    wheel, web = built_wheel
    build(tmp_path, web)
    actual = tmp_path / wheel.name
    assert hashlib.sha256(actual.read_bytes()).digest() == hashlib.sha256(wheel.read_bytes()).digest()


def test_wheel_installed_service(built_wheel, tmp_path):
    constraints = tmp_path / "runtime.txt"
    subprocess.run(["uv", "export", "--locked", "--no-default-groups", "--no-emit-project",
                    "--no-hashes", "--output-file", str(constraints)], cwd=ROOT, check=True, timeout=60)
    install_and_serve(built_wheel[0], constraints, parent=tmp_path)
