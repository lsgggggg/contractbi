"""Run real Chromium requests against an isolated default application."""
import hashlib
import json
import sqlite3

from openbi.runtime.lifecycle import write_private
from openbi.runtime.processes import identity
from tests.support.application.default_app import runtime_data
from tests.support.runtime.browser import ROOT, browser_app, catalogs, run_browser, session_bridge, write

CASES = ("clarification_options", "sse_reconnect", "live_unavailable", "offline_label")


def query_oracle():
    return json.loads((ROOT / "tests/fixtures/onboarding/oracle.json").read_text())["questions"]["Q01"]


def test_browser_request_lifecycle(tmp_path, monkeypatch):
    hold = tmp_path / "hold-query"
    monkeypatch.setenv("CONTRACTBI_TEST_HOLD_QUERY", str(hold))
    with runtime_data("browser-requests", tmp_path) as runtime, browser_app(runtime) as running:
        bridge = runtime.path / "browser-session.json"
        write_private(bridge, session_bridge(runtime.path, running.url, "w_demo"))
        oracle = query_oracle()
        inputs = write(tmp_path / "input.json", {
            "workspace_id": "w_demo", "catalog_release_id": catalogs(runtime.path)["w_demo"],
            "session_bridge": str(bridge), "observations_dir": str(tmp_path),
            "scenario_id": oracle["scenario_id"], "expected_rows": oracle["expected_rows"],
            "query_hold": str(hold),
        })
        run_browser("requests", running.url, tmp_path, len(CASES), CONTRACTBI_REQUESTS_INPUT=inputs)
        for name in CASES:
            observation = json.loads((tmp_path / f"requests_{name}.json").read_text())
            assert observation["real_browser_executed"] and observation["job_id"]
            _database_observations(runtime.path, observation)


def test_browser_saved_dashboard_survives_restart(tmp_path):
    with runtime_data("browser-storage", tmp_path) as runtime:
        pids = []
        original = None
        for stage in ("save", "restart"):
            with browser_app(runtime) as app:
                pids.append(app.pid)
                if stage == "save":
                    bridge = runtime.path / "browser-session.json"
                    write_private(bridge, session_bridge(runtime.path, app.url, "w_demo"))
                    baseline = database(runtime.path)
                saved = tmp_path / "saved.json"
                source = write(tmp_path / f"{stage}.json", {
                    "stage": stage, "session_bridge": str(bridge),
                    "catalog_release_id": catalogs(runtime.path)["w_demo"],
                    "expected_rows": query_oracle()["expected_rows"],
                    "saved_file": str(saved), "report_dir": str(tmp_path),
                })
                run_browser("storage", app.url, tmp_path, 1, CONTRACTBI_STORAGE_INPUT=source)
                observation = json.loads((tmp_path / f"{stage}-observations.json").read_text())
                assert observation["real_browser_executed"]
                snapshot = database(runtime.path)
                view = json.loads(saved.read_text())
                assert snapshot["version_count"] - baseline["version_count"] == 2
                assert snapshot["job_count"] - baseline["job_count"] == 2
                assert snapshot["execution_count"] - baseline["execution_count"] == 2
                records = [r for r in snapshot["execution_records"] if r not in baseline["execution_records"]]
                assert {r["state"] for r in records} == {"running", "completed"}
                assert len({r["execution_id"] for r in records}) == 1
                assert {r["job_id"] for r in records} == {view["job"]["object_id"]}
                completed = snapshot["completed_executions_per_job"]
                assert completed.get(view["job"]["object_id"]) == 1
                assert completed.get(view["editJob"]["object_id"], 0) == 0
                if original is None:
                    original = snapshot
                else:
                    assert snapshot == original
            assert identity(pids[-1]) is None and not (runtime.path / "admin.sock").exists()
        assert pids[0] != pids[1]


def database(data_dir):
    hashes = {}
    completed = {}
    records = []
    with sqlite3.connect((data_dir / 'state.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        for kind, identifier, ref, expected in db.execute(
            "SELECT kind,artifact_id,storage_ref,file_hash FROM artifacts WHERE available=1 AND kind!='access_context'"):
            path = data_dir / 'artifacts' / ref
            assert path.resolve() == path and path.parent == data_dir / 'artifacts'
            raw = path.read_bytes()
            assert 'sha256:' + hashlib.sha256(raw).hexdigest() == expected
            hashes[kind + ':' + identifier] = expected
            if kind == 'execution_record':
                value = json.loads(raw)
                value = value.get('payload', value)
                records.append({k: value[k] for k in ('execution_id', 'job_id', 'state')})
                if value['state'] == 'completed':
                    completed[value['job_id']] = completed.get(value['job_id'], 0) + 1
        versions = db.execute('SELECT count(*) FROM document_versions').fetchone()[0]
        executions = db.execute("SELECT count(*) FROM artifacts WHERE kind='execution_record'").fetchone()[0]
        jobs = db.execute('SELECT count(*) FROM jobs').fetchone()[0]
    return {'immutable_hashes': hashes, 'version_count': versions, 'execution_count': executions, 'job_count': jobs, 'completed_executions_per_job': completed, 'execution_records': sorted(records, key=lambda r: (r['execution_id'], r['state']))}


def _database_observations(data_dir, observed):
    """Readonly SQLite and immutable artifact byte verification; never a writer."""
    with sqlite3.connect((data_dir / 'state.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
        connection.row_factory = sqlite3.Row
        if not observed.get('job_id'):
            jobs = connection.execute('SELECT count(*) FROM jobs WHERE workspace_id=?', ('w_demo',)).fetchone()[0]
            executions = connection.execute('SELECT count(*) FROM artifacts WHERE workspace_id=? AND kind=?',
                                           ('w_demo', 'execution_record')).fetchone()[0]
            return {'database_readonly': True, 'browser_job_id_observed': False,
                    'committed_job_count': jobs, 'execution_record_count': executions,
                    'no_request_submitted': jobs == 0 and executions == 0}
        job_id = observed['job_id']
        row = connection.execute('SELECT snapshot FROM jobs WHERE workspace_id=? AND job_id=?', ('w_demo', job_id)).fetchone()
        assert row is not None
        job = json.loads(row['snapshot'])
        events = [json.loads(row['snapshot']) for row in connection.execute(
            'SELECT snapshot FROM job_events WHERE workspace_id=? AND job_id=? ORDER BY seq', ('w_demo', job_id))]
        assert [event['seq'] for event in events] == list(range(1, job['last_seq'] + 1))
        assert events[-1]['state'] == job['state']
        all_artifacts = {}
        hashes = {}
        kinds = ('execution_record', 'governed_plan', 'query_ir', 'query_evidence',
                 'result_envelope', 'fact_set', 'model_attempt', 'clarification_set')
        placeholders = ','.join('?' for _ in kinds)
        for row in connection.execute('SELECT kind,artifact_id,storage_ref,file_hash FROM artifacts WHERE workspace_id=? '
                'AND available=1 AND kind IN (' + placeholders + ')', ('w_demo', *kinds)):
            path = data_dir / 'artifacts' / row['storage_ref']
            assert path.resolve() == path and path.parent == data_dir / 'artifacts'
            raw = path.read_bytes()
            assert 'sha256:' + hashlib.sha256(raw).hexdigest() == row['file_hash']
            artifact = json.loads(raw)
            value = artifact.get('payload', artifact)
            all_artifacts[(row['kind'], row['artifact_id'])] = value
            hashes[(row['kind'], row['artifact_id'])] = row['file_hash']
    actual = {'job': job, 'committed_events': events, 'database_readonly': True,
              'query_artifact_file_hashes_verified': True}
    if 'job' in observed:
        assert job == observed['job'], 'browser job disagrees with committed SQLite snapshot'
    executions = [value for (kind, _), value in all_artifacts.items()
                  if kind == 'execution_record' and value['job_id'] == job_id]
    actual['execution_records'] = executions
    if job['outcome'] == 'answered':
        result_id = job['outputs']['result_ids'][0]
        result = all_artifacts[('result_envelope', result_id)]
        facts = all_artifacts[('fact_set', job['outputs']['fact_set_id'])]
        plan = all_artifacts[('governed_plan', job['outputs']['plan_id'])]
        evidence = next(value for (kind, _), value in all_artifacts.items()
                        if kind == 'query_evidence' and value['query_id'] == result['query_id'])
        completed = [value for value in executions if value['state'] == 'completed']
        assert len(completed) == 1 and completed[0]['result_id'] == result_id
        assert completed[0]['execution_id'] == result['execution_id']
        assert plan['request_id'] == job['request_id'] and facts['result_id'] == result_id
        assert result['query_id'] in plan['query_ids'] and evidence['plan_id'] == plan['object_id']
        assert result == observed['result'] and facts == observed['facts']
        actual.update(plan_id=plan['object_id'], plan_request_id=plan['request_id'],
            query_id=result['query_id'], execution_id=result['execution_id'], result_id=result_id,
            evidence_id=evidence['object_id'], evidence=evidence, result_rows=result['rows'],
            fact_values=[fact['value'] for fact in facts['facts']],
            result_file_hash=hashes[('result_envelope', result_id)])
    if observed['case_id'] == 'requests.sse_reconnect':
        received = observed['sse']['frames']
        by_seq = {event['seq']: event for event in events}
        assert received and all(event == by_seq[event['seq']] for event in received)
        assert set(by_seq) == {event['seq'] for event in received}
        assert len([value for value in executions if value['state'] == 'completed']) == 1
        actual['sse_replayed_committed_events_match'] = True
        actual['query_executions_completed'] = 1
    if observed['case_id'] == 'requests.live_unavailable':
        assert job['mode'] == 'live' and job['error']['code'] == 'model_unavailable'
        assert executions == [] and job['budget']['attempts_reserved'] == 0 and job['budget']['attempts_used'] == 0
        actual['query_executions_completed'] = 0
        assert not any(kind == 'model_attempt' for kind, _ in all_artifacts)
        actual['model_attempt_records'] = 0
    return actual


