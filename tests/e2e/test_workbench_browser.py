"""Exercise real query, presentation, restart and revocation flows in Chromium."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import time
from uuid import uuid4
import zipfile

from openbi.domain.contracts import ExecutionRecord, PolicyPublishInput, PolicyRelease
from openbi.domain.hashing import bytes_hash, content_hash
from openbi.runtime.admin_cli import call
from openbi.runtime.lifecycle import start, stop, write_private
from openbi.runtime.processes import identity
from tests.support.application.default_app import private_credentials
from tests.support.onboarding.real_app import (
    copy_pack, current_policy, local_app, pack, published, runtime_data,
)
from tests.support.runtime.browser import (
    ROOT, browser_app, browser_argv, browser_command, catalogs, session_bridge, write,
)
from tests.support.workbench.execution_evidence import ExecutionObserver

CASE_NAMES = ("number", "table", "bar", "line", "output_number", "output_dashboard",
              "output_both", "edit_style_table", "source_drawer", "refresh_view_restart",
              "renamed_nonenergy", "mobile_bilingual")
WORKSPACES = {"w_demo", "w_external_parcel"}
QUERY_TIMEOUT = 60_000


def inputs(releases):
    oracle = json.loads((ROOT / 'tests/fixtures/onboarding/oracle.json').read_text())
    q = oracle['questions']
    line = deepcopy(q['Q13']); table = deepcopy(line); table['proposal']['display'] = 'table'
    bar = deepcopy(q['Q08']); bar['proposal']['display'] = 'bar'
    # Independent literal arithmetic from the sample dataset: C = 31,32,NULL,34.
    gap = deepcopy(line); gap['proposal']['filters'][0]['value']['value'] = 'C'
    gap['expected_rows'] = [['2026-09-27','31.00'],['2026-09-28','32.00'],['2026-09-29',None],['2026-09-30','34.00']]
    gap.pop('completeness', None); gap.pop('cell_quality', None)
    zero_bar = deepcopy(q['Q11']); zero_bar['proposal'].update(display='bar',dimension_ids=['d_day'])
    zero_bar['expected_rows'] = [['2026-09-28','0.00']]
    zero_bar.pop('expected_columns',None); zero_bar.pop('completeness',None); zero_bar.pop('cell_quality',None)
    parcel = deepcopy(q['Q01']); parcel['proposal'].update(workspace_id='w_external_parcel',metric_ids=['m_parcels'], filters=[],
        time={'field_dimension_id':'d_delivery_date','start':'2026-08-01','end':'2026-08-02','timezone':'UTC'})
    parcel['expected_rows'] = [[oracle['parcel']['all']]]
    parcel['expected_columns'] = [{'field_id':'value','label':'配送件数','logical_type':'integer','nullable':True,'unit':'件'}]
    chosen = {'number':q['Q01'],'table':table,'bar':bar,'line':line,'renamed_nonenergy':parcel}
    return {'workbench.' + name: {'workspace_id': 'w_external_parcel' if name == 'renamed_nonenergy' else 'w_demo',
        'catalog_release_id':releases['w_external_parcel' if name == 'renamed_nonenergy' else 'w_demo'],
        'oracle':chosen.get(name,q['Q01']), 'extras':{'zero':q['Q11'],'null':q['Q12'],'gap':gap,'zero_bar':zero_bar,'preset':q['Q04']}}
        for name in CASE_NAMES}

def sanitize_trace(file, secrets, private_paths):
    """Keep the native Playwright archive playable while removing authentication/context paths."""
    replacements=[(value,b'[REDACTED]') for value in secrets]
    replacements.extend((str(value).encode(),b'<private-path>') for value in private_paths)
    temporary=file.with_name(file.name+'.sanitizing')
    count=0
    with zipfile.ZipFile(file) as source,zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED) as target:
        for member in source.infolist():
            raw=source.read(member.filename)
            for old,new in replacements:
                count+=raw.count(old);raw=raw.replace(old,new)
            target.writestr(member,raw)
    os.replace(temporary,file)
    return count

def prepare_parcel(runtime):
    with local_app(runtime) as local:
        directory = copy_pack(runtime, "parcel-demo", "unrelated-delivery")
        manifest = json.loads((directory / "pack.yaml").read_text())
        declaration = manifest["files"][0]
        lines = (directory / declaration["relative_path"]).read_text().splitlines()
        names = ["branch_key", "event_day", "item_count"]
        physical = dict(zip(lines[0].split(","), names, strict=True))
        data = directory / "data-spec/unrelated_delivery.csv"
        data.write_text("\n".join([",".join(names), *lines[1:]]) + "\n")
        declaration.update(relative_path="data-spec/unrelated_delivery.csv", sha256=hashlib.sha256(data.read_bytes()).hexdigest())
        for column in manifest["columns"]:
            column["physical_name"] = physical[column["physical_name"]]
        write(directory / "pack.yaml", manifest)
        configured = pack(local, "w_external_parcel", directory, data=data)
        published(local, "w_external_parcel", configured)


def action_result(request, runtime, observer, output, pids):
    workspace = request["workspace_id"]
    assert workspace in WORKSPACES
    action = request["action"]
    if action == "capture":
        case = request["case_id"]
        assert case in {"workbench." + name for name in CASE_NAMES}
        snapshot = observer.capture(request["reason"])
        write(output / case / "execution-observations.json", snapshot)
        return {"reference": "execution-observations/index.json", "collection_errors": snapshot["errors"],
                "record_count": len(snapshot["records"])}
    if action == "count":
        database = (runtime.path / "state.sqlite3").as_uri() + "?mode=ro"
        with sqlite3.connect(database, uri=True) as connection:
            rows = connection.execute(
                "SELECT storage_ref,file_hash FROM artifacts WHERE workspace_id=? AND kind=? AND available=1",
                (workspace, "execution_record")).fetchall()
        executions = []
        for ref, digest in rows:
            raw = (runtime.path / "artifacts" / ref).read_bytes()
            assert bytes_hash(raw) == digest
            payload = json.loads(raw)
            record = ExecutionRecord.model_validate(payload.get("payload", payload))
            if record.state == "completed":
                executions.append(record.execution_id)
        return {"count": len(executions), "execution_ids": executions}
    if action == "restart":
        stop(runtime.path, grace=2)
        assert all(identity(pid) is None for pid in pids)
        restarted = start(runtime.settings, detach=True, timeout=60, grace=2, argv_factory=browser_argv)
        pids.append(restarted.pid)
        return {"real_restart": True, "pid": restarted.pid, "same_data_dir": True, "same_port": True}
    if action == "revoke":
        raw = current_policy(runtime.path)
        previous = raw["version"]
        raw.update(object_id="policy_browser_" + uuid4().hex, version=previous + 1)
        raw["grants"] = [grant for grant in raw["grants"] if grant["actions"] == ["admin"]]
        raw["content_hash"] = content_hash("policy_release", raw)
        proposal = PolicyPublishInput(base_policy_version=previous, policy=PolicyRelease.model_validate(raw))
        reply = call("policy.publish", proposal.model_dump(mode="json"), data_dir=runtime.path,
                     workspace=workspace, session_id=private_credentials(runtime.path).session_id, timeout=60)
        assert reply["ok"]
        return {"real_policy_publish": True, "policy_receipt": reply["data"]}
    raise ValueError("Unknown browser fixture action")


def test_native_workbench(tmp_path):
    pids = []
    with runtime_data("browser-workbench", tmp_path, timeout_ms=QUERY_TIMEOUT) as runtime:
        prepare_parcel(runtime)
        with browser_app(runtime) as app, ExecutionObserver(runtime.path, tmp_path / "execution-observations") as observer:
            pids.append(app.pid)
            sessions = {workspace: session_bridge(runtime.path, app.url, workspace) for workspace in sorted(WORKSPACES)}
            private = runtime.path / "sessions.json"
            write_private(private, sessions)
            control = runtime.path / "browser-control"
            control.mkdir(mode=0o700)
            source = write(tmp_path / "input.json", inputs(catalogs(runtime.path)))
            argv, env = browser_command("workbench", app.url, tmp_path, CONTRACTBI_WORKBENCH_INPUTS=source,
                                       CONTRACTBI_WORKBENCH_SESSION=private, CONTRACTBI_WORKBENCH_ARTIFACTS=tmp_path,
                                       CONTRACTBI_WORKBENCH_CONTROL=control, CONTRACTBI_QUERY_BUDGET_MS=QUERY_TIMEOUT)
            stdout = tmp_path / "browser-result.json"
            stderr = tmp_path / "browser-stderr.log"
            secrets = [cookie["value"].encode() for session in sessions.values() for cookie in session["cookies"]]
            secrets += [value.encode() for session in sessions.values() for value in session["headers"].values()]
            with stdout.open("wb") as out, stderr.open("wb") as err:
                browser = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=out, stderr=err, start_new_session=True)
                max_seconds = 12 * 180 + 120
                deadline = time.monotonic() + max_seconds
                try:
                    while browser.poll() is None:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("Workbench browser suite did not exit")
                        for request in control.glob("*.request.json"):
                            reply = request.with_name(request.name.replace(".request.json", ".reply.json"))
                            if reply.exists():
                                continue
                            result = action_result(json.loads(request.read_text()), runtime, observer, tmp_path, pids)
                            write_private(reply, result)
                        observer.capture("browser-running", periodic=True)
                        runtime.check()
                        time.sleep(.1)
                finally:
                    if browser.poll() is None:
                        os.killpg(browser.pid, signal.SIGTERM)
                        try:
                            browser.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            os.killpg(browser.pid, signal.SIGKILL)
                            browser.wait(timeout=5)
                    for trace in tmp_path.glob("workbench.*/trace.zip"):
                        if zipfile.is_zipfile(trace):
                            sanitize_trace(trace, secrets, [runtime.path, ROOT, Path.home()])
                            with zipfile.ZipFile(trace) as archive:
                                assert not any(secret in archive.read(name) for name in archive.namelist()
                                               for secret in secrets)
                        else:
                            trace.unlink()
            assert browser.returncode == 0, stderr.read_text() or stdout.read_text()
            stats = json.loads(stdout.read_text())["stats"]
            assert stats["expected"] == len(CASE_NAMES) and stats["unexpected"] == stats["skipped"] == 0
            for name in CASE_NAMES:
                directory = tmp_path / ("workbench." + name)
                result = json.loads((directory / "report.json").read_text())
                assert result["status"] == "PASS" and result["execution_evidence"]["reference"], result
                assert result["execution_evidence"]["collection_errors"] == []
                assert (directory / "oracle-primary.png").is_file() and (directory / "trace.zip").is_file()
    assert all(identity(pid) is None for pid in pids)
