"""Eight frozen app-ready cases over uninjected default production assembly.

Every case has an runtime native private lease. Runtime state, tiny imports, graph,
resource mapping and FileSecretStore credentials are created by the product.
Two cases launch normal runtime.server; remaining cases enter default app
lifespan. Fault/driver wrappers provide barriers and observations only, while
real storage transactions and real execution DuckDB execution determine all results.
"""
import json
import os
import stat
from threading import Event
from time import monotonic
from uuid import uuid4

from execution.driver_spy import DriverSpy, analysis_calls, read_log
from application.default_app import (
    BASE, ORACLE, artifact, current_policy, drain, empty_terminal, execution_records,
    get_view, installation_snapshot, ipc_exchange, local_app, normal_server,
    observe_execution, output_counts, output_hashes, persisted, pid_exists,
    query_chain, record_safe, runtime_data, saved_artifact_hashes, submit, validate_openapi, view_hashes, wait_for, wait_job,
)
from openbi.application.service import successful
from openbi.domain.contracts import (
    CatalogApproval, CatalogInspectInput, CatalogPublishInput, ConnectionSpec,
    ImportInput, PolicyPublishInput, PolicyRelease, ResourceRegisterInput,
    SessionCreateInput, WorkspaceCreateInput,
)
from openbi.domain.hashing import bytes_hash, content_hash
from openbi.policy.identity import PermissionGate
from openbi.runtime.admin_cli import call
from openbi.runtime.lifecycle import instance
from openbi.runtime.processes import identity
from openbi.storage import Artifacts


def test_default_create_app(tmp_path, record_property):
    with runtime_data('default-create-app', tmp_path) as runtime:
        with normal_server(runtime) as (receipt, client):
            health = client.get('/health/ready')
            assert health.status_code == 200 and health.json()['status'] == 'ready'
            assert client.get('/health/live').status_code == client.get('/capabilities').status_code == 200
            initialized = installation_snapshot(runtime.path)
            job = wait_job(client, submit(client, key='default-server-q01').object_id)
            assert job.state == 'completed' and job.outcome == 'answered'
            view = get_view(client, job)
            with persisted(runtime.path) as connection:
                rows = connection.execute('SELECT artifact_id FROM artifacts WHERE kind=?', ('execution_record',)).fetchall()
                records = [artifact(runtime.path, 'execution_record', row['artifact_id'])[0] for row in rows]
            assert {row['state'] for row in records} == {'running', 'completed'}
            assert all(row['job_id'] == job.object_id for row in records)
            assert view.results[0].execution_id == next(row['execution_id'] for row in records if row['state'] == 'completed')
            observed = {'entry': 'normal runtime lifecycle/default_argv -> openbi.runtime.server -> create_app(settings)',
                'server_instance_id': receipt.instance_id, 'server_pid': receipt.pid,
                'ready': health.json(), 'installation': initialized,
                'job_id': job.object_id, 'request_id': job.request_id,
                'outputs': job.outputs.model_dump(mode='json'), 'actual_rows': view.results[0].rows,
                'actual_facts': [f.value for f in view.facts[0].facts],
                'independent_expected_rows': ORACLE['expected_rows'], 'view_hashes': view_hashes(view),
                'execution_records': records, 'actual_chain': query_chain(runtime.path, job, view),
                'saved_artifact_hashes': saved_artifact_hashes(runtime.path, job, view)}
        assert not identity(receipt.pid)
        observed['normal_stop_owned_pid_gone'] = True
    record_safe(record_property, {**runtime.observations, **observed})


def test_tiny_init_idempotent(tmp_path, record_property):
    with runtime_data('tiny-init-idempotent', tmp_path) as runtime:
        with local_app(runtime) as first:
            before = installation_snapshot(runtime.path)
            assert before['receipt']['reused'] is False
            assert before['source_snapshot_id'] == before['receipt']['source_snapshot_id']
            contracts = [artifact(runtime.path, 'contract_record', identifier)[0]
                         for identifier in before['confirmed_contract_ids']]
            assert all(row['confirmation'] == 'confirmed' for row in contracts)
            assert len(before['confirmed_contract_ids']) == 3
            first_admin = first.installation.admin_ref
        with local_app(runtime) as second:
            after = installation_snapshot(runtime.path)
            assert after == before
            assert second.installation.admin_ref == first_admin
            # Call the real import handler again: receipt reuse is demonstrated
            # by onboarding/storage itself, never inferred from matching fixture files.
            reused = successful(second.installation.administration.operations['data.import'](
                ImportInput(resource_ref='res_data', manifest_ref='res_manifest'), second.installation.context()))
            assert reused.reused and reused.source_snapshot_id == before['source_snapshot_id']
            assert reused.catalog_draft_id == before['receipt']['catalog_draft_id']
            assert installation_snapshot(runtime.path) == before
            runtime.check()
        observed = {'lifespan_starts': 2, 'installation_before': before, 'installation_after': after,
                    'actual_reused_import_receipt': reused.model_dump(mode='json'),
                    'confirmed_contract_states': [row['confirmation'] for row in contracts],
                    'unchanged_active_catalog': True, 'unchanged_analysis_and_artifact_hashes': True}
    record_safe(record_property, {**runtime.observations, **observed})


def test_data_admin_real(tmp_path, record_property):
    with runtime_data('data-admin-real', tmp_path) as runtime:
        with local_app(runtime) as local:
            before = installation_snapshot(runtime.path)
            source = local.installation.inputs / 'data-spec/station_day.csv'
            registered = ipc_exchange(local, 'resource.register', ResourceRegisterInput(
                resource_id='res_default_probe', workspace_id='w_demo', kind='csv',
                absolute_path=str(source), expected_file_hash=bytes_hash(source.read_bytes())))
            assert registered['ok'] and registered['data']['resource_id'] == 'res_default_probe'
            assert 'canonical_path' not in registered['data']
            imported = ipc_exchange(local, 'data.import', ImportInput(resource_ref='res_data', manifest_ref='res_manifest'))
            assert imported['ok'] and imported['data']['reused']
            inspected = ipc_exchange(local, 'catalog.inspect', CatalogInspectInput(
                draft_id=imported['data']['catalog_draft_id']))
            assert inspected['ok'] and inspected['data']['diagnostics'] == []
            draft = inspected['data']['draft']
            approval = CatalogApproval(draft_id=draft['draft_id'], draft_hash=draft['content_hash'],
                contract_ids=draft['contract_ids'], evidence_ids=sorted({e['evidence_id']
                    for contract in inspected['data']['contracts'] for e in contract['evidence']}),
                decision='confirm', note='Independent app-ready review of the real tiny import')
            confirmed = ipc_exchange(local, 'catalog.confirm', approval)
            assert confirmed['ok']
            body = CatalogPublishInput(draft_id=draft['draft_id'],
                confirmation_id=confirmed['data']['confirmation_id'], base_catalog_release_id=before['active_catalog_id'])
            published = ipc_exchange(local, 'catalog.publish', body)
            assert published['ok'] and published['data']['active']
            assert published['data']['catalog_release_id'] != before['active_catalog_id']
            assert artifact(runtime.path, 'resource_record', 'res_default_probe')[0]['content_hash'] == registered['data']['content_hash']
            snapshot, _ = artifact(runtime.path, 'source_snapshot', imported['data']['source_snapshot_id'])
            connection, _ = artifact(runtime.path, 'connection_spec', snapshot['connection_id'])
            spec = ConnectionSpec.model_validate({**connection, 'object_id': 'conn_default_http_probe'})
            http = []
            response = local.client.post(BASE + '/connections', json=spec.model_dump(mode='json'))
            assert response.status_code == 201
            http.append(['connection_create', response.status_code])
            response = local.client.post(BASE + '/imports', json={'resource_ref': 'res_data', 'manifest_ref': 'res_manifest'})
            assert response.status_code == 201 and response.json()['reused']
            http.append(['data_import', response.status_code])
            body = body.model_copy(update={'base_catalog_release_id': published['data']['catalog_release_id']})
            response = local.client.post(BASE + '/catalog/releases', json=body.model_dump(mode='json'))
            assert response.status_code == 201
            release = response.json()
            http.append(['catalog_publish', response.status_code])
            response = local.client.get(BASE + '/catalog/releases/' + release['object_id'])
            assert response.status_code == 200
            http.append(['catalog_read', response.status_code])
            response = local.client.get(BASE + '/sources/' + snapshot['connection_id'] + '/snapshots/' + snapshot['object_id'])
            assert response.status_code == 200 and response.json()['object_id'] == snapshot['object_id']
            http.append(['source_snapshot_read', response.status_code])
            assert installation_snapshot(runtime.path)['active_catalog_id'] == release['object_id']
            observed = {'protected_ipc_operations': ['resource.register', 'data.import', 'catalog.inspect',
                    'catalog.confirm', 'catalog.publish'], 'resource_receipt': registered['data'],
                'import_receipt': imported['data'], 'draft_id': draft['draft_id'],
                'confirmation_id': confirmed['data']['confirmation_id'], 'ipc_publish_receipt': published['data'],
                'http_operations_and_statuses': http, 'active_catalog_id': release['object_id'],
                'actual_metric_labels': {row['metric_id']: row['label'] for row in release['metrics']},
                'transport': 'real cwd-relative runtime IPC child/native storage peer credentials and default HTTP router'}
    record_safe(record_property, {**runtime.observations, **observed})


def test_all_routes_registered(tmp_path, record_property):
    with runtime_data('all-routes-registered', tmp_path) as runtime:
        with local_app(runtime) as local:
            checked = validate_openapi(local.app)
            assert len(checked['routes']) == 24
            assert local.client.get('/openapi.json').status_code == 404
    record_safe(record_property, {**runtime.observations, **checked,
                                 'app_source': 'create_app(settings) with default production owner routers'})


def test_bootstrap_ipc_private(tmp_path, record_property):
    with runtime_data('bootstrap-ipc-private', tmp_path) as runtime:
        with local_app(runtime) as local:
            store = local.installation.secrets
            root_proof = PermissionGate().require(runtime.path)
            secret_proof = PermissionGate().require(store.directory)
            bootstrap = store.read_bootstrap()
            assert bootstrap['issued_session_id'] is None
            local.client.cookies.clear()
            local.client.headers.pop('X-CSRF-Token', None)
            response = local.client.post('/session/local', json={'bootstrap_token': bootstrap['bootstrap_token']})
            assert response.status_code == 200
            cookie = response.headers['set-cookie'].lower()
            assert 'httponly' in cookie and 'samesite=strict' in cookie
            assert 'bootstrap_token' not in response.json() and 'cookie_token' not in response.json()
            assert response.headers['cache-control'] == 'no-store'
            issued = store.read_bootstrap()['issued_session_id']
            assert issued is not None
            issued_credentials = store.get(issued)
            assert local.installation.sessions.authenticate(issued_credentials.cookie_token) == issued
            repeated = local.client.post('/session/local', json={'bootstrap_token': bootstrap['bootstrap_token']})
            assert repeated.status_code == 403 and repeated.json()['error']['code'] == 'access_denied'
            created = ipc_exchange(local, 'workspace.create', WorkspaceCreateInput(
                workspace_id='w_ipc_private', label='Private IPC native evidence', kind='private'))
            assert created['ok'] and created['data']['owner_actor_id'] == 'owner1'
            rejected = ipc_exchange(local, 'workspace.create', WorkspaceCreateInput(
                workspace_id='w_wrong_nonce', label='Rejected nonce', kind='private'), wrong_nonce=True)
            assert not rejected['ok'] and rejected['error']['code'] == 'access_denied'
            receipt = ipc_exchange(local, 'session.create', SessionCreateInput(workspace_id=None, identity_mode='local_owner'))
            assert receipt['ok'] and set(receipt['data']) == {'session_file_ref', 'actor_id', 'workspace_id', 'expires_at'}
            session_path = store.directory / (receipt['data']['session_file_ref'] + '.json')
            paths = [store.directory / 'bootstrap.json', store.directory / (issued + '.json'), session_path]
            assert all(p.stat().st_uid == os.geteuid() and stat.S_IMODE(p.stat().st_mode) == 0o600
                       and PermissionGate.acl_state(p)['status'] == 'empty' for p in paths)
            sock = runtime.path / 'admin.sock'
            assert stat.S_ISSOCK(sock.stat().st_mode) and stat.S_IMODE(sock.stat().st_mode) == 0o600
            sensitive = [bootstrap['bootstrap_token'], issued_credentials.cookie_token, issued_credentials.csrf_token,
                         local.installation.identity.instance_nonce]
            public = json.dumps({'workspace': created, 'session': receipt, 'error': rejected,
                                 'health': local.client.get('/health/ready').json()})
            assert all(secret not in public for secret in sensitive)
            observed = {'bootstrap_exchange_status': response.status_code, 'bootstrap_replay_status': repeated.status_code,
                'native_data_dir_permission': root_proof, 'native_secret_dir_permission': secret_proof,
                'protected_file_modes': ['0o600'] * len(paths), 'admin_socket_mode': '0o600',
                'native_peer_transport': 'storage InstallationIdentity.from_socket and runtime ipc_client actual OS UID',
                'ipc_success_workspace': created['data'], 'wrong_nonce_error': rejected['error']['code'],
                'safe_session_receipt': receipt['data'], 'secret_values_absent_from_public_receipts': True,
                'http_cookie_flags': ['HttpOnly', 'SameSite=Strict']}
    record_safe(record_property, {**runtime.observations, **observed})


def test_normal_stop_restart_view(tmp_path, record_property):
    with runtime_data('normal-stop-restart-view', tmp_path) as runtime:
        with normal_server(runtime) as (first, client):
            initial_installation = installation_snapshot(runtime.path)
            job = wait_job(client, submit(client, key='normal-restart-q01').object_id)
            assert job.state == 'completed' and job.outcome == 'answered'
            before = get_view(client, job)
            before_hashes = view_hashes(before)
            before_file_hashes = saved_artifact_hashes(runtime.path, job, before)
            current, _ = instance(runtime.path)
            assert current['pid'] == first.pid
        assert identity(first.pid) is None
        stopped = json.loads((runtime.path / 'instance.json').read_text())
        assert stopped['active'] is False
        with normal_server(runtime) as (second, client):
            assert second.instance_id != first.instance_id and second.pid != first.pid
            after_installation = installation_snapshot(runtime.path)
            assert after_installation == initial_installation
            after = get_view(client, job)
            after_hashes = view_hashes(after)
            after_file_hashes = saved_artifact_hashes(runtime.path, job, after)
            assert after_hashes == before_hashes
            assert after_file_hashes == before_file_hashes
            assert after.version == before.version and after.binding == before.binding
            # Publish a real current policy through the normal protected IPC.
            # Keep owner administration, revoke read/query/edit, then HTTP must
            # Keep the document shell, as frozen in storage read_view, but remove
            # the binding and all cached pre-restart result/row access.
            credentials_metadata = json.loads((runtime.path / 'secrets/installation.json').read_text())
            admin_ref = credentials_metadata['admin_session_ref']
            old = current_policy(runtime.path)
            changed = {**old, 'object_id': 'policy_restart_revocation', 'version': old['version'] + 1,
                       'grants': [row for row in old['grants'] if row['actor_id'] != 'owner1' or row['actions'] == ['admin']]}
            changed['content_hash'] = content_hash('policy_release', changed)
            revoked = call('policy.publish', PolicyPublishInput(base_policy_version=old['version'],
                policy=PolicyRelease.model_validate(changed)).model_dump(mode='json'), data_dir=runtime.path,
                workspace='w_demo', session_id=admin_ref)
            assert revoked['ok']
            denied = client.get(BASE + '/dashboards/' + job.outputs.document_id)
            assert denied.status_code == 200
            denied_view = denied.json()
            assert denied_view['version'] == after.version.model_dump(mode='json')
            assert denied_view['refresh']['state'] in {'stale', 'denied'}
            assert denied_view['refresh']['error']['code'] in {'stale_authorization', 'access_denied'}
            assert denied_view['binding'] is None
            assert denied_view['results'] == denied_view['facts'] == denied_view['evidence'] == []
            observed = {'entry': 'two normal runtime lifecycle/default runtime.server instances; no reimport fixture',
                'first_instance_id': first.instance_id, 'first_pid': first.pid,
                'second_instance_id': second.instance_id, 'second_pid': second.pid,
                'first_owned_pid_gone_before_restart': True, 'job_id': job.object_id,
                'outputs': job.outputs.model_dump(mode='json'), 'actual_rows_after_restart': after.results[0].rows,
                'actual_facts_after_restart': [f.value for f in after.facts[0].facts],
                'hashes_before': before_hashes, 'hashes_after': after_hashes,
                'artifact_file_hashes_before': before_file_hashes, 'artifact_file_hashes_after': after_file_hashes,
                'installation_before': initial_installation, 'installation_after': after_installation,
                'current_acl_revocation_receipt': revoked['data'], 'post_revocation_http_status': denied.status_code,
                'post_revocation_refresh': denied_view['refresh'], 'post_revocation_bound_data_absent': True}
        assert identity(second.pid) is None
    record_safe(record_property, {**runtime.observations, **observed})


def test_cancel_timeout_real(tmp_path, monkeypatch, record_property):
    branches = []
    with runtime_data('cancel-timeout-real', tmp_path, timeout_ms=10000) as runtime:
        with local_app(runtime) as local:
            baseline = output_counts(local.installation.db)
            with observe_execution(monkeypatch, local.installation.db) as executions:
                factory = local.service.queries
                original_driver = factory.driver_factory
                try:
                    for branch in ('cancel', 'deadline'):
                        marker = tmp_path / (branch + '-native-connected')
                        release = tmp_path / (branch + '-native-release')
                        spy = DriverSpy(str(tmp_path / (branch + '-driver.jsonl')), uuid4().hex,
                            case_id='application.INT.cancel_timeout_real.' + branch, barrier=str(marker), release=str(release))
                        factory.driver_factory = spy
                        started = monotonic()
                        job = submit(local.client, key='default-' + branch)
                        try:
                            wait_for(marker.exists, 'real DuckDB-connected child barrier', timeout=9)
                            log = read_log(spy.log)
                            pids = {row['pid'] for row in log}
                            assert len(pids) == 1 and all(row['kind'] == 'control' for row in log)
                            pid = next(iter(pids))
                            assert pid != os.getpid() and pid_exists(pid)
                            captured = executions[-1]
                            executor = captured['executor']
                            wait_for(lambda: executor.last_controls == (False, False, False), 'real native extension controls')
                            assert executor.job_id == job.object_id and captured['request_id'] == job.request_id
                            if branch == 'cancel':
                                reply = local.client.post(BASE + '/jobs/' + job.object_id + '/cancel', json={},
                                    headers={'Idempotency-Key': 'default-cancel-request'})
                                assert reply.status_code == 202
                            final = wait_job(local.client, job.object_id)
                            elapsed = monotonic() - started
                            drain(local.service)
                            expected_state, expected_error = ('cancelled', 'interrupted') if branch == 'cancel' else ('failed', 'query_timeout')
                            assert final.state == expected_state
                            if branch == 'deadline':
                                assert final.outcome == 'timeout' and final.error.code == expected_error
                                assert elapsed >= runtime.settings.query.timeout_ms / 1000
                            else:
                                assert final.outcome == 'cancelled' and final.error is None
                            assert executor.last_child_pid == pid and executor.last_child_exit not in (None, 0)
                            assert not pid_exists(pid)
                            records = execution_records(local.installation.db, job.object_id)
                            assert {row.state for row in records} == {'running', expected_state} and len(records) == 2
                            assert all(row.job_id == job.object_id and row.result_id is None and row.materialized_rows == 0 for row in records)
                            assert next(row for row in records if row.state == expected_state).error.code == expected_error
                            assert analysis_calls(spy.log) == [] and output_counts(local.installation.db) == baseline
                            event = empty_terminal(local.installation.db, final)
                            branches.append({'branch': branch, 'job_id': job.object_id, 'request_id': job.request_id,
                                'execution_records': [row.model_dump(mode='json') for row in records],
                                'state': final.state, 'outcome': final.outcome, 'terminal_event': event,
                                'child_pid': pid, 'child_exit': executor.last_child_exit, 'child_gone_after_join': True,
                                'controls': list(executor.last_controls), 'driver_control_calls': len(log),
                                'driver_analysis_calls': 0, 'elapsed_seconds': elapsed,
                                'query_timeout_ms': runtime.settings.query.timeout_ms,
                                'barrier': 'real DuckDB connection and delegated controls; before diagnostic SQL; no fabricated results'})
                        finally:
                            release.write_text('release\n')
                finally:
                    factory.driver_factory = original_driver
        observed = {'branches': branches, 'output_counts_before_and_after': baseline,
                    'test_instrumentation': 'real default factory driver barrier and actual QueryExecutor observer only'}
    record_safe(record_property, {**runtime.observations, **observed})


def test_storage_revocation_real(tmp_path, monkeypatch, record_property):
    branches = []
    with runtime_data('storage-revocation-real', tmp_path) as runtime:
        with local_app(runtime) as local:
            database = local.installation.db
            baseline_job = wait_job(local.client, submit(local.client, key='default-fault-baseline').object_id)
            assert baseline_job.state == 'completed' and baseline_job.outcome == 'answered'
            get_view(local.client, baseline_job)
            baseline_counts, baseline_hashes = output_counts(database), output_hashes(database)
            faults = []
            armed = False
            original_prepare = database.store.prepare
            def prepare(data):
                nonlocal armed
                reference = original_prepare(data)
                if b'openbi/document_version/v1' in data:
                    armed = True
                return reference
            def fault(stage):
                nonlocal armed
                if stage == 'before_commit' and armed:
                    armed = False
                    faults.append(stage)
                    raise OSError('test-only one-shot before_commit publication fault')
            with observe_execution(monkeypatch, database) as observed:
                with monkeypatch.context() as patch:
                    patch.setattr(database.store, 'prepare', prepare)
                    patch.setattr(database, 'fault', fault)
                    failed = wait_job(local.client, submit(local.client, key='default-publication-storage').object_id)
                    drain(local.service)
                assert failed.state == 'failed' and failed.error.code == 'storage_unavailable'
                assert faults == ['before_commit'] and not armed
                assert output_counts(database) == baseline_counts and output_hashes(database) == baseline_hashes
                captured = observed[-1]
                output = captured['answer'].value
                assert output.result.rows == ORACLE['expected_rows'] and output.record.state == 'completed'
                assert output.record.job_id == failed.object_id
                assert captured['request_id'] == failed.request_id
                executor = captured['executor']
                assert executor.last_child_exit == 0 and not pid_exists(executor.last_child_pid)
                assert executor.last_controls == (False, False, False)
                records = execution_records(database, failed.object_id)
                assert len(records) == 1 and records[0].state == 'running'
                with database.transaction(write=False) as connection:
                    orphans = database.store.orphans(Artifacts(database, connection).references())
                assert orphans
                branches.append({'branch': 'storage', 'job_id': failed.object_id,
                    'rows_before_fault': output.result.rows, 'unpublished_completed_execution': output.record.model_dump(mode='json'),
                    'durable_execution_records': [row.model_dump(mode='json') for row in records],
                    'fault_stages': faults, 'fault_count': 1,
                    'fault_boundary': 'actual storage SQLite before_commit after document_version staging; one-shot OSError',
                    'terminal_event': empty_terminal(database, failed), 'retained_orphan_count': len(orphans),
                    'child_pid': executor.last_child_pid, 'child_exit': executor.last_child_exit,
                    'planner_request_id': captured['request_id'], 'controls': list(executor.last_controls)})

            reached, release = Event(), Event()
            def completed_query(executor, answer):
                assert answer.kind == 'ok' and answer.value.result.rows == ORACLE['expected_rows']
                reached.set()
                assert release.wait(20), 'publication barrier was not released'
            with observe_execution(monkeypatch, database, completed_query) as observed:
                pending = submit(local.client, key='default-publication-revocation')
                try:
                    wait_for(reached.is_set, 'actual query completion before publication')
                    with database.transaction(write=False) as connection:
                        old = local.installation.auth.policy(connection, 'w_demo')
                    raw = old.model_dump(mode='json')
                    raw.update(object_id='policy_publication_revocation', version=old.version + 1)
                    for grant in raw['grants']:
                        if grant['actor_id'] == 'owner1':
                            grant['actions'] = [action for action in grant['actions'] if action != 'query']
                    raw['content_hash'] = content_hash('policy_release', raw)
                    receipt = successful(local.installation.policies.publish_policy(PolicyPublishInput(
                        base_policy_version=old.version, policy=PolicyRelease.model_validate(raw)), local.installation.context()))
                    assert local.installation.auth.resolve_access(local.installation.admin_ref, 'w_demo', 'query').kind == 'error'
                finally:
                    release.set()
                failed = wait_job(local.client, pending.object_id)
                drain(local.service)
                assert failed.state == 'failed' and failed.outcome == 'invalid' and failed.error.code == 'stale_authorization'
                assert output_counts(database) == baseline_counts and output_hashes(database) == baseline_hashes
                captured = observed[-1]
                executor, output = captured['executor'], captured['answer'].value
                assert executor.last_child_exit == 0 and not pid_exists(executor.last_child_pid)
                assert output.record.job_id == failed.object_id and output.record.state == 'completed'
                assert captured['request_id'] == failed.request_id and executor.last_controls == (False, False, False)
                records = execution_records(database, failed.object_id)
                assert len(records) == 1 and records[0].state == 'running'
                branches.append({'branch': 'policy_revocation', 'job_id': failed.object_id,
                    'rows_before_revocation': output.result.rows, 'unpublished_completed_execution': output.record.model_dump(mode='json'),
                    'policy_receipt': receipt.model_dump(mode='json'), 'job_error': failed.error.code,
                    'durable_execution_records': [row.model_dump(mode='json') for row in records],
                    'terminal_event': empty_terminal(database, failed),
                    'barrier': 'after real execution result, before binding/publication; actual storage PolicyService commits current policy',
                    'child_pid': executor.last_child_pid, 'child_exit': executor.last_child_exit,
                    'planner_request_id': captured['request_id'], 'controls': list(executor.last_controls)})
        observations = {'branches': branches, 'preserved_baseline_job_id': baseline_job.object_id,
                        'output_counts_before_and_after': baseline_counts,
                        'output_hashes_before_and_after': baseline_hashes}
    record_safe(record_property, {**runtime.observations, **observations})
