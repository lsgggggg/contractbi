#!/usr/bin/env python3
"""Validate a release wheel and start it outside the checkout in a fresh venv."""
import argparse
import base64
import csv
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen
from zipfile import ZipFile

if __package__:
    from .verify_demo import verify as verify_demo
    from .verify_http import verify
else:
    from verify_demo import verify as verify_demo
    from verify_http import verify

ROOT = Path(__file__).resolve().parents[1]
INSTALLED_PROBE = """
import json, sys
from pathlib import Path
import openbi
from openbi.domain import contracts

prefix = Path(sys.prefix).resolve()
assert Path(openbi.__file__).resolve().is_relative_to(prefix)
assert Path(contracts.__file__).resolve().is_relative_to(prefix)
assert not list(Path.cwd().iterdir())
fixtures = json.load(sys.stdin)
assert set(contracts.TYPES) == {row["name"] for row in fixtures}
for row in fixtures:
    name = row["name"]
    adapter = contracts.adapter(name)
    assert name in contracts.__all__ and adapter is contracts.TYPES[name]
    adapter.validate_json(row["valid"])
    try:
        adapter.validate_json(row["invalid"])
    except ValueError:
        pass
    else:
        raise AssertionError(name + ": invalid example accepted")
print(f"Imported openbi from the independent wheel installation; exercised {len(fixtures)} adapters")
"""


def verify_members(wheel):
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names)), "Duplicate wheel members"
        for name in names:
            path = PurePosixPath(name)
            assert not path.is_absolute() and ".." not in path.parts
            assert {"harness", "tests", "__pycache__"}.isdisjoint(path.parts)
        records = [name for name in names if name.endswith(".dist-info/RECORD")]
        assert len(records) == 1
        record = records[0]
        rows = list(csv.reader(io.StringIO(archive.read(record).decode())))
        assert len(rows) == len(names) and {row[0] for row in rows} == set(names)
        for name, digest, size in rows:
            if name == record:
                assert (digest, size) == ("", "")
            else:
                content = archive.read(name)
                expected = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
                assert digest == "sha256=" + expected and size == str(len(content)), name
        for source in ("contracts/schemas", "contracts/auxiliary", "samples/energy-demo",
                       "samples/energy-showcase", "samples/parcel-demo"):
            for path in (ROOT / source).rglob("*"):
                if path.is_file():
                    name = "openbi/assets/" + path.relative_to(ROOT).as_posix()
                    assert archive.read(name) == path.read_bytes(), name
        assert archive.read("openbi/assets/contracts/contract-manifest.json") == (
            ROOT / "contracts/contract-manifest.json").read_bytes()
        assert "openbi/runtime/static/index.html" in names
        assert any(name.endswith("/licenses/THIRD_PARTY_LICENSES.md") for name in names)
        print(f"Wheel RECORD and bundled resources verified ({len(names)} files)")


def install_and_serve(wheel, constraints=None, *, parent=None):
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv is required to create the isolated test installation")
    clean_env = dict(os.environ)
    for key in list(clean_env):
        if key in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"} or key.startswith("OPENBI_"):
            del clean_env[key]
    native_temp = Path("/tmp").resolve()
    with TemporaryDirectory(prefix="contractbi-wheel-verify-", dir=parent or native_temp) as directory, \
            TemporaryDirectory(prefix="cbi-state-", dir=native_temp) as native_state:
        where = Path(directory)
        cwd = where / "cwd"
        cwd.mkdir()
        venv = where / "venv"
        subprocess.run([uv, "venv", "--python", sys.executable, str(venv)],
                       cwd=cwd, env=clean_env, check=True)
        python, binary = (venv / "bin" / name for name in ("python", "contractbi"))
        install = [uv, "pip", "install", "--python", str(python)]
        if constraints is not None:
            install += ["--constraint", str(constraints)]
        subprocess.run([*install, str(wheel)], cwd=cwd, env=clean_env, check=True)
        runtime_env = dict(clean_env, PATH=f"{venv / 'bin'}:/usr/bin:/bin")
        index = json.loads((ROOT / "tests/fixtures/contracts/index.json").read_text())
        examples = [{"name": row["name"], **{
            mode: (ROOT / row[mode]).read_text() for mode in ("valid", "invalid")
        }} for row in index]
        subprocess.run([str(python), "-c", INSTALLED_PROBE], input=json.dumps(examples), text=True,
                       cwd=cwd, env=runtime_env, check=True, timeout=30)
        data = Path(native_state) / "data"
        data.mkdir(mode=0o700)
        config = Path(native_state) / "settings.json"
        settings = json.loads((ROOT / "config/container.json").read_text())
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            settings["port"] = port.getsockname()[1]
        settings.update(data_dir=str(data), allowed_resource_roots=[str(data)])
        config.write_text(json.dumps(settings))

        def cli(*args):
            result = subprocess.run([str(binary), *args], cwd=cwd, env=runtime_env,
                                    capture_output=True, text=True, timeout=90)
            print(f"contractbi {' '.join(args[:1])} → {result.returncode}\n{result.stdout.strip()}")
            if result.returncode:
                print(result.stderr, file=sys.stderr)
                if (data / "server.log").is_file():
                    print((data / "server.log").read_text(), file=sys.stderr)
                result.check_returncode()
            return result.stdout

        assert "usage: contractbi" in cli("--help")
        refused = subprocess.run([str(binary), "up", "--harness-fault", "--json"],
                                 cwd=cwd, env=runtime_env, capture_output=True, text=True, timeout=30)
        assert refused.returncode == 3 and json.loads(refused.stdout)["error"]["code"] == "invalid_contract"
        assert json.loads(cli("doctor"))["ok"]
        assert json.loads(cli("doctor", "--config", str(config), "--json"))["ok"]
        started = False
        try:
            result = cli("up", "--mode", "offline", "--data-dir", str(data), "--config", str(config),
                         "--detach", "--wait-ready", "--json")
            started = True
            reply = json.loads(result)
            assert reply["ok"]
            verify(reply["data"]["url"])
        finally:
            if started:
                stopped = json.loads(cli("stop", "--data-dir", str(data), "--wait", "--json"))
                assert stopped["ok"] and not (data / "admin.sock").exists(), stopped
                try:
                    with urlopen(reply["data"]["url"] + "/health/ready", timeout=3):
                        raise AssertionError("Stopped service is still accepting requests")
                except URLError:
                    pass

        demo_data = Path(native_state) / "demo"
        launched = json.loads(cli("demo", "--data-dir", str(demo_data), "--port", str(settings["port"]),
                                  "--detach", "--no-browser", "--json"))
        try:
            assert launched["ok"] and "bootstrap_file_ref" not in launched["data"]
            url = launched["data"]["url"]
            verify_demo(url)
            verify(url)
        finally:
            stopped = json.loads(cli("stop", "--data-dir", str(demo_data), "--json"))
            assert stopped["ok"] and not (demo_data / "admin.sock").exists(), stopped


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--constraints", type=Path)
    args = parser.parse_args()
    wheel = args.wheel.resolve(strict=True)
    verify_members(wheel)
    install_and_serve(wheel, args.constraints.resolve(strict=True) if args.constraints else None)
