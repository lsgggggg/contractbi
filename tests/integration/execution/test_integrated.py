"""Frozen real-app additions and explicit unfulfilled environment probes."""
import asyncio
from contextlib import ExitStack, nullcontext
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from application.default_app import (
    artifact, drain, empty_terminal, execution_records, installation_snapshot,
    normal_server, observe_execution, output_counts, output_hashes,
    persisted, pid_exists, query_chain, runtime_data, saved_artifact_hashes,
    validate_openapi, view_hashes, wait_for,
)
from openbi.domain.contracts import (
    EditProposal, JobSnapshot, QueryEvidence, RefreshRequest, ResultEnvelope,
    SessionCreateInput,
)
from openbi.domain.hashing import canonical_json
from openbi.runtime.processes import identity
from openbi.storage.repositories import envelope
from tests.support.execution.driver_spy import analysis_calls, read_log
from tests.support.execution.timing import POSITIVE_QUERY_TIMEOUT_MS, QUERY_STARTUP_BUDGET_MS
from tests.support.execution.integrated import (
    BASE, PRODUCT, ORACLE, actual_app, case_state, check_answer, driver_window, import_pack, ipc_exchange,
    observations, publish_import, reader_identity, read_view, restore_baseline,
    revoke, send, wait_job,
)

CASE_IDS = (
    'normal_restart',
    'app_q01',
    'app_q02',
    'app_q03',
    'app_q04',
    'app_q05',
    'app_q06',
    'app_q07',
    'app_q08',
    'app_q09',
    'app_q10',
    'app_q11',
    'app_q12',
    'app_q13',
    'app_q14',
    'app_q15',
    'app_q16',
    'app_v1',
    'app_v2',
    'app_v3',
    'app_v4',
    'app_v5',
    'app_v6_count',
    'app_v6_sum',
    'app_v7',
    'app_v8',
    'import_confirm_publish',
    'atomic_graph_recipe_record',
    'q15_edit_zero_execution',
    'refresh_same_snapshot',
    'app_refresh_new_source_rebuild',
    'refresh_cas',
    'http_acl_routes',
    'http_csrf',
    'sse_revocation',
    'cancel_actual',
    'timeout_actual',
    'revoke_execution',
    'unsafe_sql_actual',
)


@pytest.fixture(scope='module')
def default_app(tmp_path_factory):
    external = tmp_path_factory.mktemp('execution-integrated-default')
    opened = []
    with ExitStack() as stack:
        def obtain():
            if not opened:
                opened.append(stack.enter_context(actual_app('execution-integrated-shared', external)))
            return opened[0]
        yield obtain
    if opened:
        assert opened[0].runtime.observations['lease_cleaned']
        target = external / '_runtime_cleanup.json'
        target.write_text(json.dumps(opened[0].runtime.observations, indent=2) + '\n')


def completed(local, question='Q01'):
    job = wait_job(local.client, send(local, ORACLE['questions'][question]['proposal']).object_id)
    return job, check_answer(local, job, ORACLE['questions'][question])


def refreshed(local, original, revision=1, target=None):
    body = RefreshRequest(base_version_id=original.outputs.version_id,
        expected_binding_revision=revision, target=target or {'kind': 'same_snapshot'})
    response = local.client.post(BASE + '/dashboards/' + original.outputs.document_id + '/refresh',
        json=body.model_dump(mode='json'), headers={'Idempotency-Key': 'execution-refresh-' + uuid4().hex})
    assert response.status_code == 202, response.json().get('error')
    return JobSnapshot.model_validate(response.json())


@pytest.mark.parametrize('case_id', CASE_IDS)
def test_real_case(case_id, default_app, tmp_path, monkeypatch):
    slug = case_id
    evidence = tmp_path
    detail = {'case_id': case_id, 'phase': 'integrated', 'status': 'PASS'}
    try:
        if slug.startswith('app_q'):
            local = default_app(); question = 'Q' + slug[-2:]; expected = ORACLE['questions'][question]
            with driver_window(local, tmp_path, case_id) as spy:
                actor = reader_identity(local) if expected['actor_id'] == 'reader_a' else nullcontext()
                with actor:
                    job = wait_job(local.client, send(local, expected['proposal']).object_id)
                    if expected['expected_outcome'] == 'rejected':
                        assert job.state == 'failed' and job.error.code == expected['error']
                        assert read_log(spy.log) == []
                        empty_terminal(local.installation.db, job)
                    else:
                        view = check_answer(local, job, expected)
                        assert len(analysis_calls(spy.log)) == 2
                        detail.update(result=view.results[0].model_dump(mode='json'),
                                      facts=view.facts[0].model_dump(mode='json'),
                                      binding=view.binding.model_dump(mode='json'))
                detail.update(job=job.model_dump(mode='json'), **observations(local, spy))
        elif slug.startswith('app_v'):
            local = default_app(); variation = slug.split('_')[1].upper()
            spec = json.loads((PRODUCT / 'tests/fixtures/onboarding/variations' / (variation + '.json')).read_text())
            restore_baseline(local)
            with driver_window(local, tmp_path, case_id) as spy:
                if variation == 'V1': spy.close_delay_seconds = 1.5
                imported = import_pack(local, tmp_path, variation)
                if variation == 'V2':
                    assert not imported['ok'] and imported['error']['code'] == spec['expected']['error']
                    assert read_log(spy.log) == []
                    detail.update(import_reply=imported)
                elif variation == 'V3':
                    assert imported['ok']
                    denied = publish_import(local, imported['data'], expect_error=spec['expected']['error'])
                    assert read_log(spy.log) == []
                    detail.update(import_reply=imported, publish_reply=denied)
                else:
                    assert imported['ok']
                    published = publish_import(local, imported['data'])
                    index = 1 if slug.endswith('_sum') else 0
                    expected = spec['expected']
                    if variation == 'V6':
                        # V6 has two separately frozen literal answers.
                        expected = expected['count'] if index == 0 else expected['sum']
                    raw = spec['submissions'][index]['payload']['proposal']
                    old = local.service.queries.settings
                    if variation == 'V7':
                        from openbi.config.settings import RuntimeSettings
                        mapping = local.runtime.settings.to_mapping(); mapping['query']['max_rows'] = 2
                        local.service.queries.settings = RuntimeSettings.from_mapping(mapping)
                    try:
                        job = wait_job(local.client, send(local, raw).object_id)
                    finally:
                        local.service.queries.settings = old
                    if expected.get('expected_outcome') == 'rejected':
                        assert job.state == 'failed' and job.error.code == expected['error']
                        assert read_log(spy.log) == []
                    else:
                        view = check_answer(local, job, expected)
                        assert len(analysis_calls(spy.log)) == 2
                        records = execution_records(local.installation.db, job.object_id)
                        terminal = next(r for r in records if r.state == 'completed')
                        assert terminal.materialized_rows == view.results[0].row_count
                        if variation == 'V7':
                            assert terminal.observed_rows == 3 and terminal.materialized_rows == 2
                            assert view.results[0].completeness.status == 'truncated'
                        if variation == 'V8':
                            assert 'secret_cost' not in json.dumps(view.model_dump(mode='json'))
                        detail.update(result=view.results[0].model_dump(mode='json'),
                                      record=terminal.model_dump(mode='json'))
                    detail.update(import_reply=imported, publish_reply=published, job=job.model_dump(mode='json'))
                detail.update(**observations(local, spy))
        elif slug == 'normal_restart':
            with runtime_data(case_id.replace('.', '-'), tmp_path) as runtime:
                from openbi.config.settings import RuntimeSettings
                mapping = runtime.settings.to_mapping()
                mapping['query']['timeout_ms'] = POSITIVE_QUERY_TIMEOUT_MS
                runtime.settings = RuntimeSettings.from_mapping(mapping)
                with normal_server(runtime) as (first, client):
                    # A normal separate runtime process, with no testing app factory.
                    raw = ORACLE['questions']['Q01']['proposal']
                    from tests.support.execution.integrated import send as submit_real
                    from types import SimpleNamespace
                    local = SimpleNamespace(client=client)
                    job = wait_job(client, submit_real(local, raw).object_id)
                    detail['initial_normal_job'] = job.model_dump(mode='json')
                    assert job.state == 'completed', job.error
                    response = client.get(BASE + '/dashboards/' + job.outputs.document_id)
                    from openbi.domain.contracts import DashboardReadView
                    before = DashboardReadView.model_validate(response.json())
                    hashes = saved_artifact_hashes(runtime.path, job, before)
                    installed = installation_snapshot(runtime.path)
                    # Q15 presentation edits must also survive a normal restart.
                    q15 = wait_job(client, submit_real(local, ORACLE['questions']['Q15']['proposal']).object_id)
                    assert q15.state == 'completed'
                    q15_view = DashboardReadView.model_validate(client.get(
                        BASE + '/dashboards/' + q15.outputs.document_id).json())
                    q15_original = q15_view
                    with persisted(runtime.path) as connection:
                        before_edits = connection.execute('SELECT count(*) FROM artifacts WHERE kind=?',
                                                          ('execution_record',)).fetchone()[0]
                    for action in ({'kind': 'switch_table'}, {'kind': 'restyle', 'title': 'Persisted execution Q15 table'}):
                        body = EditProposal(**envelope('edit_proposal', 'edit_' + uuid4().hex, 'w_demo'),
                            dashboard_id=q15.outputs.document_id, base_version_id=q15_view.version.object_id,
                            target_widget_id=q15_view.version.document_snapshot.widgets[0].widget_id, action=action)
                        response = client.post(BASE + '/dashboards/' + q15.outputs.document_id + '/edits',
                            json=body.model_dump(mode='json'), headers={'Idempotency-Key': 'restart-edit-' + uuid4().hex})
                        assert response.status_code == 202
                        edit_job = wait_job(client, response.json()['object_id']); assert edit_job.state == 'completed'
                        q15_view = DashboardReadView.model_validate(client.get(
                            BASE + '/dashboards/' + q15.outputs.document_id).json())
                    with persisted(runtime.path) as connection:
                        after_edits = connection.execute('SELECT count(*) FROM artifacts WHERE kind=?',
                                                         ('execution_record',)).fetchone()[0]
                    assert after_edits == before_edits
                    assert q15_view.results == q15_original.results
                    assert q15_view.version.document_snapshot.widgets[0].type == 'table'
                    assert q15_view.version.document_snapshot.widgets[0].title == 'Persisted execution Q15 table'
                assert identity(first.pid) is None
                with normal_server(runtime) as (second, client):
                    response = client.get(BASE + '/dashboards/' + job.outputs.document_id)
                    after = DashboardReadView.model_validate(response.json())
                    assert view_hashes(before) == view_hashes(after)
                    assert saved_artifact_hashes(runtime.path, job, after) == hashes
                    assert installation_snapshot(runtime.path) == installed
                    assert after.results[0].rows == ORACLE['questions']['Q01']['expected_rows']
                    assert after.results[0].columns == before.results[0].columns
                    restarted_q15 = DashboardReadView.model_validate(client.get(
                        BASE + '/dashboards/' + q15.outputs.document_id).json())
                    assert view_hashes(restarted_q15) == view_hashes(q15_view)
                    assert restarted_q15.results[0].rows == ORACLE['questions']['Q15']['expected_rows']
                    detail.update(first_pid=first.pid, second_pid=second.pid,
                                  before_hashes=view_hashes(before), after_hashes=view_hashes(after),
                                  artifact_hashes=hashes, normal_default_runtime=True,
                                  q15_saved_and_restarted=True, q15_additional_executions=0,
                                  q15_version_hash=view_hashes(restarted_q15)['version'])
                assert identity(second.pid) is None
            detail.update(runtime.observations)
        else:
            fault_timeout = 15000 if slug == 'timeout_actual' else POSITIVE_QUERY_TIMEOUT_MS
            with case_state(default_app(), timeout_ms=fault_timeout,
                            explicit_publication=slug == 'import_confirm_publish') as local:
                with driver_window(local, tmp_path, case_id) as spy:
                    db = local.installation.db
                    if slug == 'import_confirm_publish':
                        before = installation_snapshot(local.runtime.path)
                        published = restore_baseline(local)
                        assert published['data']['catalog_release_id'] != before['active_catalog_id']
                        job, view = completed(local, 'Q09')
                        assert view.results[0].pins.catalog_release_id == published['data']['catalog_release_id']
                        detail.update(published=published, committed_chain=query_chain(local.runtime.path, job, view))
                    elif slug == 'atomic_graph_recipe_record':
                        with observe_execution(monkeypatch, db) as executions:
                            job, view = completed(local)
                            drain(local.service)
                        chain = query_chain(local.runtime.path, job, view)
                        entry = view.binding.entries[0]
                        recipe, _ = artifact(local.runtime.path, 'query_recipe', entry.recipe_id)
                        query, _ = artifact(local.runtime.path, 'query_ir', entry.query_id)
                        records = execution_records(db, job.object_id)
                        record = next(r for r in records if r.state == 'completed')
                        assert record.result_id == entry.result_id and record.execution_id == entry.execution_id
                        assert query['object_id'] == recipe['document_query_id']
                        assert record.materialized_rows == 1 and record.observed_rows == 1
                        assert executions[0]['executor'].last_child_exit == 0
                        assert not pid_exists(executions[0]['executor'].last_child_pid)
                        assert executions[0]['executor'].last_controls == (False, False, False)
                        detail.update(chain=chain, recipe=recipe, record=record.model_dump(mode='json'))
                    elif slug == 'q15_edit_zero_execution':
                        job, original = completed(local, 'Q15'); counts = len(read_log(spy.log))
                        current = original
                        for action in ({'kind': 'switch_table'}, {'kind': 'restyle', 'title': 'execution verified endpoint table'}):
                            body = EditProposal(**envelope('edit_proposal', 'edit_' + uuid4().hex, 'w_demo'),
                                dashboard_id=job.outputs.document_id, base_version_id=current.version.object_id,
                                target_widget_id=current.version.document_snapshot.widgets[0].widget_id, action=action)
                            response = local.client.post(BASE + '/dashboards/' + job.outputs.document_id + '/edits',
                                json=body.model_dump(mode='json'), headers={'Idempotency-Key': 'execution-edit-' + uuid4().hex})
                            assert response.status_code == 202
                            edited = wait_job(local.client, response.json()['object_id'])
                            assert edited.state == 'completed'
                            current = read_view(local, edited)
                            assert current.results == original.results and current.facts == original.facts
                            assert current.version.document_snapshot.widgets[0].query_id == original.version.document_snapshot.widgets[0].query_id
                            assert len(read_log(spy.log)) == counts
                        assert current.version.document_snapshot.widgets[0].type == 'table'
                        assert current.version.document_snapshot.widgets[0].title == 'execution verified endpoint table'
                        assert view_hashes(current)['version'] != view_hashes(original)['version']
                        detail.update(new_driver_executions=0, original_query_id=original.results[0].query_id,
                                      edited_version=current.version.object_id)
                    elif slug in {'refresh_same_snapshot', 'app_refresh_new_source_rebuild', 'refresh_cas'}:
                        original, before = completed(local); saved = saved_artifact_hashes(local.runtime.path, original, before)
                        target = None
                        if slug == 'app_refresh_new_source_rebuild':
                            imported = import_pack(local, tmp_path, 'V1'); assert imported['ok']
                            published = publish_import(local, imported['data'])
                            target = {'kind': 'new_source', 'source_snapshot_id': imported['data']['source_snapshot_id'],
                                      'catalog_release_id': published['data']['catalog_release_id']}
                        if slug == 'refresh_cas':
                            reached, release = Event(), Event()
                            def hold(executor, answer):
                                assert answer.kind == 'ok'; reached.set(); assert release.wait(30)
                            with observe_execution(monkeypatch, db, hold):
                                first = refreshed(local, original)
                                try:
                                    wait_for(reached.is_set, 'real query completion before CAS',
                                        timeout=(QUERY_STARTUP_BUDGET_MS + POSITIVE_QUERY_TIMEOUT_MS) / 1000 + 10)
                                    second = refreshed(local, original)
                                finally:
                                    release.set()
                                final = wait_job(local.client, first.object_id)
                                loser = wait_job(local.client, second.object_id)
                            assert final.state == 'completed' and loser.state == 'failed'
                            assert loser.error.code == 'run_binding_conflict' and loser.outputs.result_ids == []
                            detail['cas_loser'] = loser.model_dump(mode='json')
                        else:
                            final = wait_job(local.client, refreshed(local, original, target=target).object_id)
                        assert final.state == 'completed'
                        after = read_view(local, final)
                        assert after.version == before.version and after.binding.revision == 2
                        assert after.results[0].query_id != before.results[0].query_id
                        assert final.outputs.plan_id != original.outputs.plan_id
                        assert saved_artifact_hashes(local.runtime.path, original, before) == saved
                        if target:
                            assert after.results[0].pins.source_snapshot_id == target['source_snapshot_id']
                            assert after.results[0].pins.catalog_release_id == target['catalog_release_id']
                            old_ir, _ = artifact(local.runtime.path, 'query_ir', before.results[0].query_id)
                            new_ir, _ = artifact(local.runtime.path, 'query_ir', after.results[0].query_id)
                            assert old_ir['source_snapshot_id'] != new_ir['source_snapshot_id']
                        assert after.results[0].rows == ORACLE['questions']['Q01']['expected_rows']
                        detail.update(new_plan_id=final.outputs.plan_id, new_query_id=after.results[0].query_id,
                                      old_hashes=saved, binding=after.binding.model_dump(mode='json'))
                    elif slug == 'http_acl_routes':
                        job, view = completed(local); count = len(read_log(spy.log))
                        validate_openapi(local.app)
                        from openbi.domain.contracts import WorkspaceCreateInput
                        assert ipc_exchange(local, 'workspace.create', WorkspaceCreateInput(
                            workspace_id='w_execution_other', label='execution second real workspace', kind='synthetic_demo'))['ok']
                        # Creation installs this workspace's actual owner policy.
                        # Foreign metric/column grants cannot be copied into an empty workspace.
                        with db.transaction(write=False) as connection:
                            foreign_policy = local.installation.auth.policy(connection, 'w_execution_other')
                        assert foreign_policy.version == 1
                        assert all(not grant.metric_ids and not grant.column_ids for grant in foreign_policy.grants)
                        for suffix, value in (('results', view.results[0]), ('facts', view.facts[0]), ('query-evidence', view.evidence[0])):
                            foreign = local.client.get('/api/v1/workspaces/w_foreign/' + suffix + '/' + value.object_id)
                            assert foreign.status_code == 403 and foreign.json()['error']['code'] == 'access_denied'
                            crossed = local.client.get('/api/v1/workspaces/w_execution_other/' + suffix + '/' + value.object_id)
                            assert crossed.status_code == 404 and crossed.json()['error']['code'] == 'access_denied'
                            assert local.client.get(BASE + '/' + suffix + '/missing_execution').status_code == 404
                        # Keep the same grants but change the current approved policy fingerprint.
                        from openbi.domain.contracts import PolicyPublishInput, PolicyRelease
                        from openbi.domain.hashing import content_hash
                        with db.transaction(write=False) as connection:
                            old = local.installation.auth.policy(connection, 'w_demo')
                        raw = old.model_dump(mode='json'); raw.update(object_id='policy_fingerprint_execution', version=old.version + 1)
                        raw['content_hash'] = content_hash('policy_release', raw)
                        assert ipc_exchange(local, 'policy.publish', PolicyPublishInput(
                            base_policy_version=old.version, policy=PolicyRelease.model_validate(raw)))['ok']
                        for suffix, value in (('results', view.results[0]), ('facts', view.facts[0]), ('query-evidence', view.evidence[0])):
                            response = local.client.get(BASE + '/' + suffix + '/' + value.object_id)
                            assert response.status_code == 409 and response.json()['error']['code'] == 'stale_authorization'
                        assert len(read_log(spy.log)) == count
                        detail.update(read_denials=12, additional_driver_executions=0)
                    elif slug == 'http_csrf':
                        from application.default_app import submission
                        saved = local.client.headers.pop('X-CSRF-Token')
                        response = local.client.post(BASE + '/requests', json=submission().model_dump(mode='json'),
                            headers={'Idempotency-Key': 'execution-csrf-reject'})
                        assert response.status_code == 403
                        local.client.headers['X-CSRF-Token'] = saved
                        local.client.cookies.clear()
                        response = local.client.get(BASE + '/results/missing_execution')
                        assert response.status_code == 403 and read_log(spy.log) == []
                        detail.update(csrf_status=403, no_identity_status=403)
                    elif slug == 'sse_revocation':
                        job, _ = completed(local); count = len(read_log(spy.log))
                        import openbi.api.requests.routes as routes
                        original_stream = routes.event_stream
                        revoked = []
                        async def stream(*args, **kwargs):
                            async for frame in original_stream(*args, **kwargs):
                                yield frame
                                if not revoked:
                                    revoked.append(await asyncio.to_thread(revoke, local))
                        monkeypatch.setattr(routes, 'event_stream', stream)
                        response = local.client.get(BASE + '/jobs/' + job.object_id + '/events')
                        assert response.status_code == 200 and len(revoked) == 1
                        assert response.text.count('event: task') == 1
                        assert job.last_seq > 1 and len(read_log(spy.log)) == count
                        rejected = local.client.get(BASE + '/jobs/' + job.object_id)
                        assert rejected.status_code == 404 and rejected.json()['error']['code'] == 'access_denied'
                        detail.update(real_http_sse_frames=1, last_committed_seq=job.last_seq,
                                      current_acl_rechecked=True, additional_driver_executions=0)
                    elif slug in {'cancel_actual', 'timeout_actual', 'revoke_execution'}:
                        baseline = output_counts(db)
                        marker, release = tmp_path / 'connected', tmp_path / 'release'
                        spy.barrier, spy.release = str(marker), str(release)
                        with observe_execution(monkeypatch, db) as executions:
                            started = monotonic()
                            job = send(local, ORACLE['questions']['Q01']['proposal'])
                            try:
                                wait_for(marker.exists, 'actual spawned DuckDB barrier',
                                    timeout=(QUERY_STARTUP_BUDGET_MS + fault_timeout) / 1000 - (1 if slug == 'timeout_actual' else 0))
                                if slug == 'cancel_actual':
                                    response = local.client.post(BASE + '/jobs/' + job.object_id + '/cancel', json={},
                                        headers={'Idempotency-Key': 'execution-cancel'})
                                    assert response.status_code == 202
                                elif slug == 'revoke_execution':
                                    revoke(local)
                                if slug == 'revoke_execution':
                                    # Read the real persisted terminal snapshot after this actor lost read permission.
                                    def terminal():
                                        from openbi.storage import Jobs
                                        with db.transaction(write=False) as connection:
                                            value = Jobs(db, connection).get('w_demo', job.object_id)
                                        return value if value.state in {'failed', 'cancelled', 'completed'} else None
                                    final = wait_for(terminal, 'revoked job terminal',
                                        timeout=(QUERY_STARTUP_BUDGET_MS + fault_timeout) / 1000 + 10)
                                else:
                                    final = wait_job(local.client, job.object_id, timeout_ms=fault_timeout)
                                drain(local.service)
                            finally:
                                release.write_text('release\n')
                        executor = executions[0]['executor']
                        assert not pid_exists(executor.last_child_pid) and executor.last_child_exit not in (None, 0)
                        assert analysis_calls(spy.log) == [] and output_counts(db) == baseline
                        records = execution_records(db, job.object_id)
                        assert len(records) == 2 and all(r.result_id is None and r.materialized_rows == 0 for r in records)
                        if slug == 'cancel_actual': assert final.state == 'cancelled'
                        elif slug == 'timeout_actual':
                            assert final.error.code == 'query_timeout' and final.outcome == 'timeout'
                            assert monotonic() - started >= fault_timeout / 1000
                        else: assert final.error.code == 'stale_authorization'
                        detail.update(terminal=empty_terminal(db, final), child_pid=executor.last_child_pid,
                                      child_exit=executor.last_child_exit, child_joined=True,
                                      records=[r.model_dump(mode='json') for r in records],
                                      elapsed_seconds=monotonic() - started, timeout_ms=fault_timeout)
                    elif slug == 'unsafe_sql_actual':
                        original_execute = __import__('openbi.execution.runner', fromlist=['QueryExecutor']).QueryExecutor.execute
                        from openbi.execution.runner import QueryExecutor
                        def tampered(executor, bundle, context, cancellation):
                            attack = bundle.model_copy(update={'sql_template': "SELECT * FROM read_parquet('https://example.invalid/execution-v9')"})
                            return original_execute(executor, attack, context, cancellation)
                        monkeypatch.setattr(QueryExecutor, 'execute', tampered)
                        job = wait_job(local.client, send(local, ORACLE['questions']['Q01']['proposal']).object_id)
                        assert job.state == 'failed' and job.error.code == 'unsafe_sql'
                        assert read_log(spy.log) == []
                        detail.update(terminal=empty_terminal(db, job), driver_executions=0)
                    else:
                        raise AssertionError('unimplemented frozen integrated case: ' + slug)
                    detail.update(**observations(local, spy))
            detail['shared_real_lifespan'] = True
            detail['cleanup_evidence'] = '_runtime_cleanup.json'
    except BaseException as error:
        detail.update(status='FAIL', failure_type=type(error).__name__, failure_code=getattr(error, 'code', None))
        raise
    finally:
        # Keep actual driver/terminal evidence on assertion failures too.
        if 'local' in locals() and getattr(local, '_execution_last_window', None) is not None:
            for key, value in local._execution_last_window.items(): detail.setdefault(key, value)
        if 'job' in locals() and isinstance(job, JobSnapshot):
            detail.setdefault('job', job.model_dump(mode='json'))
            if 'local' in locals() and hasattr(local, 'installation'):
                detail['terminal_execution_records'] = [r.model_dump(mode='json') for r in
                    execution_records(local.installation.db, job.object_id)]
        # Paths and credential values are deliberately not part of these observations.
        assert not {'cookie_token', 'csrf_token', 'bootstrap_token', 'instance_nonce'} & set(detail)
        (evidence / (case_id + '.json')).write_text(json.dumps(detail, ensure_ascii=False, indent=2) + '\n')
