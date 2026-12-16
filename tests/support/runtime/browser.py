"""Shared browser fixtures for genuine app sessions and read-only observations."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from openbi.runtime.admin_cli import call
from openbi.runtime.lifecycle import write_private
from openbi.runtime.preflight import permission_evidence
from tests.support.runtime.server import browser_session, server

ROOT = Path(__file__).resolve().parents[3]


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return path


def browser_argv(config, nonce, instance_id, bootstrap_ref):
    return [sys.executable, str(Path(__file__).with_name("browser_worker.py")),
            "--config", str(config), "--instance-nonce", nonce, "--instance-id", instance_id,
            "--bootstrap-file-ref", bootstrap_ref]


@contextmanager
def browser_app(runtime):
    with server(runtime.settings, argv_factory=browser_argv,
                permission_gate=permission_evidence) as started:
        yield started


def session_bridge(data, url, workspace):
    class Bridge:
        def add_cookies(self, cookies):
            self.cookies = cookies

        def set_extra_http_headers(self, headers):
            self.headers = headers

    response = call("session.create", {"workspace_id": workspace, "identity_mode": "local_owner"},
                    data_dir=data, timeout=60)
    assert response["ok"]
    context = Bridge()
    browser_session(context, data / "secrets" / (response["data"]["session_file_ref"] + ".json"), url)
    return {"cookies": context.cookies, "headers": context.headers}


def catalogs(data):
    with sqlite3.connect((data / "state.sqlite3").as_uri() + "?mode=ro", uri=True) as connection:
        return dict(connection.execute("SELECT workspace_id,active_catalog_id FROM workspaces"))


def browser_command(project, url, folder, **inputs):
    env = dict(os.environ, CONTRACTBI_BROWSER_URL=url, CONTRACTBI_BROWSER_OUTPUT=str(folder / "playwright"),
               **{key: str(value) for key, value in inputs.items()})
    argv = ["pnpm", "--dir", "web", "exec", "playwright", "test", "--project", project,
            "--config", "playwright.config.ts", "--reporter=json"]
    return argv, env


def run_browser(project, url, folder, count, **inputs):
    argv, env = browser_command(project, url, folder, **inputs)
    result = subprocess.run(argv, env=env, cwd=ROOT, text=True, capture_output=True, timeout=480)
    write_private(folder / f"{project}-playwright.log", {"stdout": result.stdout, "stderr": result.stderr})
    assert result.returncode == 0, result.stderr or result.stdout
    stats = json.loads(result.stdout)["stats"]
    assert stats["expected"] == count and stats["unexpected"] == stats["skipped"] == 0, stats
