"""Supplemental real-service fault evidence, outside the app-ready denominator.

Graph, initial credentials and resource lookup are the existing RealHarness
fixtures. These tests do not cover default create_app/runtime.server, tiny
initialization, FileSecretStore, native privacy isolation or production IPC.
The driver barrier delegates to real DuckDB and never supplies query results.
All eight default-assembly app-ready cases retain their original BLOCKED gate.
"""
import os
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import func, select

from execution.driver_spy import DriverSpy, analysis_calls, read_log
from tests.integration.application.test_real_query import ORACLE, RealHarness, real_harness
from openbi.domain.contracts import ExecutionRecord
from openbi.domain.hashing import bytes_hash, canonical_json
from openbi.policy import Authorizer
from openbi.policy.session import SessionService
from openbi.storage import Artifacts, Database, Jobs
from openbi.storage import models as m


OUTPUT_KINDS = (
    'governed_plan', 'query_ir', 'execution_bundle', 'query_evidence',
    'result_envelope', 'fact_set', 'document_version', 'query_recipe', 'run_binding',
)
SCOPE = {
    'default_assembly_app_ready_claim': False,
    'default_runtime_server_claim': False,
    'tiny_import_or_private_credentials_claim': False,
    'fixture_boundary': 'initial graph, in-memory credentials and immutable resource lookup',
}


def wait_for(predicate, description, timeout=40):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if predicate():
            return
        sleep(.01)
    raise AssertionError(f'timed out waiting for {description}')


def drain(h):
    # A cancelled JobSnapshot can precede executor cleanup. Wait for the actual
    # scheduler work to finish before checking process exit or durable evidence.
    wait_for(lambda: h.service.scheduler.queue.unfinished_tasks == 0, 'query work cleanup')


def pid_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def published_counts(database):
    with database.transaction(write=False) as connection:
        values = {kind: connection.execute(select(func.count()).select_from(m.artifacts).where(
            m.artifacts.c.workspace_id == 'w_demo', m.artifacts.c.kind == kind,
        )).scalar() for kind in OUTPUT_KINDS}
        values['dashboard_rows'] = connection.execute(select(func.count()).select_from(m.dashboards)).scalar()
        values['version_rows'] = connection.execute(select(func.count()).select_from(m.document_versions)).scalar()
        values['recipe_rows'] = connection.execute(select(func.count()).select_from(m.query_recipes)).scalar()
        return values


def executions(database):
    with database.transaction(write=False) as connection:
        identifiers = list(connection.execute(select(m.artifacts.c.artifact_id).where(
            m.artifacts.c.workspace_id == 'w_demo', m.artifacts.c.kind == 'execution_record',
        )).scalars())
        artifacts = Artifacts(database, connection)
        return [artifacts.get('w_demo', 'execution_record', identifier, ExecutionRecord)
                for identifier in identifiers]


def empty_outputs(job):
    assert job.outputs.model_dump(mode='json') == {
        'plan_id': None, 'result_ids': [], 'fact_set_id': None,
        'document_id': None, 'version_id': None, 'run_binding_id': None,
    }


def terminal_event(h, job):
    with h.state.db.transaction(write=False) as connection:
        event = Jobs(h.state.db, connection).events('w_demo', job.object_id)[-1]
    assert event.stage == 'terminal' and event.state == job.state and event.seq == job.last_seq
    assert event.artifact_ref is None
    return event


def blocked_driver(h, case):
    marker = h.state.root / (case + '-driver-ready')
    spy = DriverSpy(str(h.state.root / (case + '-driver.jsonl')), uuid4().hex,
                    case_id=case, barrier=str(marker))
    # DriverSpy performs real duckdb.connect(read_only=True) and delegates every
    # executed statement. Its only fault control is a pre-analysis barrier.
    h.factory.driver_factory = spy
    return spy, marker


def await_native_child(h, spy, marker, job):
    wait_for(marker.exists, 'real DuckDB connection and pre-analysis child barrier')
    log = read_log(spy.log)
    assert log and all(row['kind'] == 'control' for row in log)
    child_pids = {row['pid'] for row in log}
    assert len(child_pids) == 1
    pid = next(iter(child_pids))
    assert pid != os.getpid() and pid_exists(pid)
    wait_for(lambda: h.executors[0].last_controls == (False, False, False), 'native controls')
    assert len(h.executors) == 1 and h.executors[0].job_id == job.object_id
    assert h.components[0][2].planner.request_id == job.request_id
    assert executions(h.state.db)[0].state == 'running'
    return pid


def check_failed_child(h, job, pid, spy, before, *, execution_state, error):
    drain(h)
    executor = h.executors[0]
    assert executor.last_child_pid == pid and executor.last_child_exit is not None
    assert executor.last_child_exit != 0 and not pid_exists(pid)
    assert executor.last_controls == (False, False, False)
    empty_outputs(job)
    assert published_counts(h.state.db) == before
    records = executions(h.state.db)
    assert len(records) == 2 and {row.state for row in records} == {'running', execution_state}
    assert len({row.execution_id for row in records}) == 1
    assert all(row.job_id == job.object_id and row.result_id is None and row.materialized_rows == 0
               for row in records)
    failed = next(row for row in records if row.state == execution_state)
    assert failed.error.code == error
    assert analysis_calls(spy.log) == []
    event = terminal_event(h, job)
    return {
        **SCOPE, 'job_id': job.object_id, 'request_id': job.request_id,
        'state': job.state, 'outcome': job.outcome,
        'job_error': job.error.model_dump(mode='json') if job.error else None,
        'outputs': job.outputs.model_dump(mode='json'),
        'execution_records': [row.model_dump(mode='json') for row in records],
        'owned_child_pid': pid, 'child_exit': executor.last_child_exit, 'child_alive_after_join': False,
        'duckdb_controls': list(executor.last_controls),
        'driver_control_calls': len(read_log(spy.log)), 'driver_analysis_calls': 0,
        'fault_boundary': 'real DuckDB-connected execution child blocked before diagnostic SQL; no fake result',
        'terminal_event': event.model_dump(mode='json'), 'published_counts': before,
    }


def test_real_child_cancellation_support(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        before = published_counts(h.state.db)
        spy, marker = blocked_driver(h, 'cancel')
        job = h.service.submit(h.context, h.submission('both'), 'cancel-child-support')
        pid = await_native_child(h, spy, marker, job)
        final = h.service.cancel(h.context, job.object_id, 'cancel-child-request')
        assert final.state == 'cancelled' and final.outcome == 'cancelled'
        observed = check_failed_child(h, final, pid, spy, before,
                                      execution_state='cancelled', error='interrupted')
        assert h.service.get(h.context, job.object_id) == final
        record_property('real_fault_support', observed)


def test_real_query_deadline_support(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        before = published_counts(h.state.db)
        spy, marker = blocked_driver(h, 'deadline')
        started = monotonic()
        job = h.service.submit(h.context, h.submission('both'), 'deadline-support')
        pid = await_native_child(h, spy, marker, job)
        final = h.wait(job.object_id)
        assert final.state == 'failed' and final.outcome == 'timeout', final
        assert final.error.code == 'query_timeout'
        elapsed = monotonic() - started
        assert elapsed >= h.settings.query.timeout_ms / 1000
        observed = check_failed_child(h, final, pid, spy, before,
                                      execution_state='failed', error='query_timeout')
        record_property('real_fault_support', {
            **observed, 'query_timeout_ms': h.settings.query.timeout_ms, 'elapsed_seconds': elapsed,
            'fault_boundary': 'real executor deadline; connected child held by declared driver barrier',
        })


def test_real_publication_storage_fault_support(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        before = published_counts(h.state.db)
        faults, actual_query = [], []
        armed = False
        original_prepare, original_fault = h.state.db.store.prepare, h.state.db.fault

        def observed_query(_job, answer):
            assert answer.kind == 'ok', answer
            actual_query.append(answer.value)

        def prepare(data):
            nonlocal armed
            ref = original_prepare(data)
            # The version is constructed inside the real publication transaction,
            # after progress transactions and successful real execution execution.
            if b'openbi/document_version/v1' in data:
                armed = True
            return ref

        def storage_fault(stage):
            nonlocal armed
            if stage == 'before_commit' and armed:
                armed = False
                faults.append(stage)
                raise OSError('test-only one-shot publication storage fault')

        h.after_execute = observed_query
        h.state.db.store.prepare, h.state.db.fault = prepare, storage_fault
        try:
            job = h.service.submit(h.context, h.submission('both'), 'storage-fault-support')
            final = h.wait(job.object_id)
            drain(h)
            assert final.state == 'failed' and final.error.code == 'storage_unavailable', final
            assert faults == ['before_commit'] and not armed
            empty_outputs(final)
            assert published_counts(h.state.db) == before
            assert len(actual_query) == len(h.executors) == 1
            output, executor = actual_query[0], h.executors[0]
            assert output.result.rows == ORACLE['questions']['Q01']['expected_rows']
            assert output.record.state == 'completed' and output.record.job_id == final.object_id
            assert executor.last_child_exit == 0 and not pid_exists(executor.last_child_pid)
            records = executions(h.state.db)
            # execution succeeded, but its completed record belongs to the aborted
            # atomic publication. Only the earlier running evidence persists.
            assert len(records) == 1 and records[0].state == 'running'
            assert records[0].execution_id == output.record.execution_id and records[0].result_id is None
            event = terminal_event(h, final)
            with h.state.db.transaction(write=False) as connection:
                references = Artifacts(h.state.db, connection).references()
            orphans = h.state.db.store.orphans(references)
            assert orphans
            record_property('real_fault_support', {
                **SCOPE, 'job_id': final.object_id, 'request_id': final.request_id,
                'state': final.state, 'outcome': final.outcome, 'error': final.error.code,
                'rows_executed_before_fault': output.result.rows,
                'unpublished_completed_execution': output.record.model_dump(mode='json'),
                'durable_execution_records': [row.model_dump(mode='json') for row in records],
                'child_pid': executor.last_child_pid, 'child_exit': executor.last_child_exit,
                'duckdb_controls': list(executor.last_controls),
                'fault_stages': faults, 'fault_count': len(faults),
                'fault_boundary': 'one-shot OSError in real storage before_commit after version staging; not physical disk outage',
                'outputs': final.outputs.model_dump(mode='json'),
                'published_counts_before': before, 'published_counts_after': published_counts(h.state.db),
                'terminal_event': event.model_dump(mode='json'), 'retained_orphan_count': len(orphans),
            })
        finally:
            h.state.db.store.prepare, h.state.db.fault = original_prepare, original_fault
            h.after_execute = None


def view_hashes(h, job):
    answer = h.service.bindings.read_view(job.outputs.document_id, h.context)
    assert answer.kind == 'ok', answer
    view = answer.value
    assert view.refresh.state == 'ready' and view.binding.job_id == job.object_id
    assert view.version.object_id == job.outputs.version_id
    assert view.binding.binding_id == job.outputs.run_binding_id
    assert view.results[0].rows == ORACLE['questions']['Q01']['expected_rows']
    assert view.facts[0].facts[0].value == ORACLE['questions']['Q01']['expected_rows'][0][0]
    payloads = {
        'document': view.version.document_snapshot.model_dump(mode='json'),
        'version': view.version.model_dump(mode='json'), 'binding': view.binding.model_dump(mode='json'),
        'results': [row.model_dump(mode='json') for row in view.results],
        'facts': [row.model_dump(mode='json') for row in view.facts],
        'evidence': [row.model_dump(mode='json') for row in view.evidence],
    }
    hashes = {kind: bytes_hash(canonical_json(value)) for kind, value in payloads.items()}
    identities = [('document_version', view.version.object_id), ('run_binding', view.binding.binding_id)]
    identities += [('result_envelope', row.object_id) for row in view.results]
    identities += [('fact_set', row.object_id) for row in view.facts]
    identities += [('query_evidence', row.object_id) for row in view.evidence]
    with h.state.db.transaction(write=False) as connection:
        artifacts = Artifacts(h.state.db, connection)
        for kind, identifier in identities:
            row = artifacts.row('w_demo', kind, identifier)
            digest = bytes_hash(h.state.db.store.read(row['storage_ref'], row['file_hash']))
            assert digest == row['file_hash']
            hashes[kind + ':' + identifier] = digest
    return view, hashes


def test_real_store_reopen_current_acl_hash_support(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        drain(h)
        initial_view, before_hashes = view_hashes(h, original)
        before_counts = published_counts(h.state.db)
        saved = h.state
        settings = h.settings
        old_context_id = h.context.object_id
        child = h.executors[0]
        assert child.last_child_exit == 0 and not pid_exists(child.last_child_pid)
    # The first context exited normally: real RequestService.close and
    # Database.close ran. Construct only a new Database, never another Fixture.
    closed_sqlite_hash = bytes_hash(saved.db.path.read_bytes())
    database = Database(saved.db.data_dir, allowed_root=saved.root)
    fresh = None
    try:
        authorizer = Authorizer(database)
        sessions = SessionService(database, 'owner1', saved.sessions.secrets)
        owner_session = sessions.authenticate(saved.sessions.secrets.get(saved.owner_sid).cookie_token)
        assert owner_session == saved.owner_sid

        def context():
            answer = authorizer.resolve_access(owner_session, 'w_demo', 'query')
            assert answer.kind == 'ok', answer
            return answer.value

        fresh_state = SimpleNamespace(db=database, auth=authorizer, root=saved.root,
            settings=settings, resources=saved.resources, sessions=sessions, context=context)
        fresh = RealHarness(fresh_state)
        fresh.service.start()
        assert fresh.context.object_id != old_context_id
        with database.transaction(write=False) as connection:
            authorizer.current(connection, fresh.context, 'read')
            restored = Jobs(database, connection).get('w_demo', original.object_id)
        assert restored == original
        after_view, after_hashes = view_hashes(fresh, restored)
        assert before_hashes == after_hashes
        assert initial_view.version == after_view.version and initial_view.binding == after_view.binding
        assert published_counts(database) == before_counts
        assert not fresh.components and not fresh.executors
        # Reopened storage also honors current ACL/session state, rather than
        # serving a cached pre-close view after the real session is revoked.
        sessions.revoke(owner_session)
        denied = fresh.service.bindings.read_view(original.outputs.document_id, fresh.context)
        assert denied.kind == 'error' and denied.error.code == 'access_denied'
        record_property('real_fault_support', {
            **SCOPE, 'fault_boundary': 'RequestService/SQLite reopen only; no default runtime runtime lifecycle',
            'fixture_initializations': 1, 'database_openings': 2,
            'job_id': original.object_id, 'outputs': original.outputs.model_dump(mode='json'),
            'initial_child_pid': child.last_child_pid, 'initial_child_exit': child.last_child_exit,
            'rows': after_view.results[0].rows,
            'fact_values': [row.value for row in after_view.facts[0].facts],
            'closed_sqlite_hash': closed_sqlite_hash,
            'hashes_before_close': before_hashes, 'hashes_after_reopen': after_hashes,
            'published_counts': before_counts, 'fresh_query_executions': 0,
            'fresh_access_context_id': fresh.context.object_id,
            'current_policy_version': fresh.context.policy_version,
            'auth_version': fresh.context.auth_version, 'post_reopen_revocation_error': denied.error.code,
            'credential_boundary': 'existing in-memory credential fixture reused; no FileSecretStore proof',
        })
    finally:
        try:
            if fresh is not None:
                fresh.service.close()
        finally:
            database.close()
