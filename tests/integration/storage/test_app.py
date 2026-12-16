"""Real owner assembly; only fault/authorization barriers are test controlled."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import sqlite3
import stat
from threading import Event

import pytest
from sqlalchemy import select
from storage.app import (BASE, PRODUCT, ORACLE, active, authenticate, hashes, ipc,
    local_app, normal_app, persisted, record, runtime_data, submission, submit, terminal, view, wait)
from openbi.domain.contracts import (CatalogApproval, CatalogInspectInput, CatalogPublishInput,
    CatalogRelease, ImportInput, PolicyPublishInput, PolicyRelease, RefreshRequest, SessionCreateInput,
    WorkspaceCreateInput)
from openbi.domain.hashing import bytes_hash, canonical_json, content_hash
from openbi.policy.identity import PermissionGate
from openbi.storage import Artifacts, IngestionRepository
from openbi.storage import models as m


def test_normal_restart_idempotency(record_property):
    with runtime_data('restart') as r:
        with normal_app(r) as (first, client):
            accepted = submit(client, 'storage-restart')
            job = terminal(client, accepted.object_id)
            assert job.state == 'completed' and job.outcome == 'answered', job.model_dump(mode='json')
            before = view(client, job)
            historical = view(client, job, True)
            assert historical == before
            retry = submit(client, 'storage-restart')
            assert retry.object_id == job.object_id
            altered = submission().model_copy(update={'output_mode': 'number'})
            conflict = client.post(BASE + '/requests', json=altered.model_dump(mode='json'),
                                  headers={'Idempotency-Key': 'storage-restart'})
            assert conflict.status_code == 409
            saved = hashes(r.path)
            with persisted(r.path) as c:
                versions = c.execute('SELECT count(*) FROM document_versions').fetchone()[0]
                last = json.loads(c.execute('SELECT snapshot FROM job_events WHERE job_id=? ORDER BY seq DESC LIMIT 1',
                                            (job.object_id,)).fetchone()[0])
            assert versions == 1 and last['state'] == 'completed'
        with normal_app(r) as (second, client):
            assert second.instance_id != first.instance_id
            restored = view(client, job)
            assert restored == before and hashes(r.path) == saved
            assert view(client, job, True) == historical
            assert submit(client, 'storage-restart').object_id == job.object_id
        data = {'job_id': job.object_id, 'version_id': job.outputs.version_id,
                'immutable_hashes': saved, 'content_hash_before_after': bytes_hash(canonical_json(before.model_dump(mode='json'))),
                'restarts': 1, 'version_count': versions, 'terminal_event_seq': last['seq'],
                'server_pids': [first.pid, second.pid], 'both_owned_processes_joined': True}
    record(record_property, r, **data)


def test_native_default_credentials_and_bootstrap(record_property):
    with runtime_data('credentials') as r:
        with local_app(r) as (app, client, install):
            data_proof = PermissionGate().require(r.path)
            secret_proof = PermissionGate().require(install.secrets.directory)
            credentials = install.secrets.get(install.admin_ref)
            bootstrap = install.secrets.read_bootstrap()
            client.cookies.clear()
            response = client.post('/session/local', json={'bootstrap_token': bootstrap['bootstrap_token']})
            assert response.status_code == 200
            assert {'csrf_token', 'actor_id'} <= set(response.json())
            assert 'httponly' in response.headers['set-cookie'].lower()
            assert 'samesite=strict' in response.headers['set-cookie'].lower()
            assert response.headers['cache-control'] == 'no-store'
            replay = client.post('/session/local', json={'bootstrap_token': bootstrap['bootstrap_token']})
            assert replay.status_code == 403
            receipt = ipc(install, 'session.create', SessionCreateInput(workspace_id=None, identity_mode='local_owner'))
            assert receipt['ok'] and set(receipt['data']) == {'session_file_ref','actor_id','workspace_id','expires_at'}
            refused = ipc(install, 'workspace.create', WorkspaceCreateInput(workspace_id='w_bad_nonce',
                label='Refused nonce', kind='private'), wrong_nonce=True)
            assert not refused['ok'] and refused['error']['code'] == 'access_denied'
            session_file = install.secrets.directory / (receipt['data']['session_file_ref'] + '.json')
            assert session_file.stat().st_uid == os.geteuid() and stat.S_IMODE(session_file.stat().st_mode) == 0o600
            assert PermissionGate.acl_state(session_file)['status'] == 'empty'
            private = ipc(install, 'workspace.create', WorkspaceCreateInput(workspace_id='w_native_private',
                label='Private synthetic boundary', kind='private'))
            assert private['ok']
            authenticate(client, credentials, r.url)
            forbidden = client.post('/session/synthetic', json={'workspace_id':'w_native_private','actor_id':'owner1'})
            assert forbidden.status_code == 403
            missing_csrf = client.post('/session/synthetic', json={'workspace_id':'w_demo','actor_id':'reader_a'},
                headers={'X-CSRF-Token':''})
            assert missing_csrf.status_code == 403
            synthetic = client.post('/session/synthetic', json={'workspace_id':'w_demo','actor_id':'reader_a'})
            assert synthetic.status_code == 200 and synthetic.json()['actor_id'] == 'reader_a'
            client.headers['X-CSRF-Token'] = synthetic.json()['csrf_token']
            refused_import = client.post(BASE + '/imports', json={'resource_ref':'res_data','manifest_ref':'res_manifest'})
            assert refused_import.status_code == 403
            sock = r.path / 'admin.sock'
            assert stat.S_ISSOCK(sock.stat().st_mode) and stat.S_IMODE(sock.stat().st_mode) == 0o600
            sensitive = [credentials.cookie_token, credentials.csrf_token, bootstrap['bootstrap_token'], install.identity.instance_nonce]
            assert all(secret not in json.dumps(receipt) for secret in sensitive)
            data = {'root_proof': data_proof, 'secrets_proof': secret_proof,
                    'session_mode': '0o600', 'socket_mode': '0o600', 'actual_peer_uid': os.geteuid(),
                    'bootstrap_replay_status': replay.status_code, 'safe_receipt_fields': sorted(receipt['data']),
                    'synthetic_demo_status': synthetic.status_code, 'synthetic_private_status': forbidden.status_code,
                    'missing_csrf_status': missing_csrf.status_code, 'synthetic_admin_status': refused_import.status_code}
    record(record_property, r, **data)


def test_real_route_metadata_and_http_errors(record_property):
    with runtime_data('routes') as r:
        with local_app(r) as (app, client, install):
            operations = json.loads((PRODUCT / 'contracts/http/operations.json').read_text())['operations']
            specification = app.openapi()
            tested = []
            for op in operations:
                actual = specification['paths'][op['path']][op['method'].lower()]
                assert actual['operationId'] == op['operation_id']
                assert actual['x-openbi-owner'] == op['owner']
                expected_auth = {k: v for k, v in op['auth'].items() if v is not None}
                assert {k: v for k, v in actual['x-openbi-auth'].items() if v is not None} == expected_auth
                assert actual['x-openbi-privacy'] == op['privacy']
                assert set(actual['responses']) == {str(op['success_status']), *map(str, op['error_statuses'])}
                for status in op['error_statuses']:
                    if op['owner'] == 'storage':
                        assert actual['responses'][str(status)]['content']['application/json']['schema']['$ref'].endswith('/ErrorResponse')
                tested.append(op['operation_id'])
            assert len(tested) == 24
            job = terminal(client, submit(client, 'storage-route-query').object_id)
            view(client, job)
            listing = client.get(BASE + '/dashboards/' + job.outputs.document_id + '/versions')
            assert listing.status_code == 200 and len(listing.json()['items']) == 1
            statuses = []
            for tail in ['/dashboards/no_such_document', '/dashboards/' + job.outputs.document_id + '/versions/no_such_version',
                         '/dashboards/illegal%3Bid', '/dashboards/' + job.outputs.document_id + '/versions?limit=0']:
                response = client.get(BASE + tail)
                assert response.status_code in (404, 422)
                assert set(response.json()) == {'error', 'request_id'}
                assert '38.00' not in response.text and 'cookie_token' not in response.text
                statuses.append(response.status_code)
            client.cookies.clear()
            denied = client.get(BASE + '/dashboards/' + job.outputs.document_id)
            assert denied.status_code == 403
    record(record_property, r, frozen_operations=tested, error_statuses=statuses, unauthenticated_status=denied.status_code)


def review(install):
    imported = ipc(install, 'data.import', ImportInput(resource_ref='res_data', manifest_ref='res_manifest'))
    assert imported['ok'] and imported['data']['reused']
    inspected = ipc(install, 'catalog.inspect', CatalogInspectInput(draft_id=imported['data']['catalog_draft_id']))
    assert inspected['ok'] and not inspected['data']['diagnostics']
    draft = inspected['data']['draft']
    approval = CatalogApproval(draft_id=draft['draft_id'], draft_hash=draft['content_hash'],
        contract_ids=draft['contract_ids'], evidence_ids=sorted({e['evidence_id'] for c in inspected['data']['contracts']
            for e in c['evidence']}), decision='confirm', note='Explicit storage integrated administrator review')
    approved = ipc(install, 'catalog.confirm', approval)
    assert approved['ok']
    return imported, inspected, CatalogPublishInput(draft_id=draft['draft_id'],
        confirmation_id=approved['data']['confirmation_id'], base_catalog_release_id=active(install.directory))


def test_fresh_import_definition_publication(record_property):
    with runtime_data('fresh-import') as r:
        assert not (r.path / 'state.sqlite3').exists()
        with local_app(r) as (app, client, install):
            original = active(r.path)
            imported, inspected, body = review(install)
            repository = IngestionRepository(install.db, install.auth, install.context())
            pack = json.loads((install.inputs / 'pack.yaml').read_text())
            stored = repository.imported('w_demo', pack['pack_id'], pack['pack_version'], imported['data']['manifest_hash'])
            assert stored and stored.reused is False  # Stored receipt came from the fresh real scan.
            assert repository.analysis_path('w_demo', stored.source_snapshot_id).is_file()
            definition_hashes = []
            for contract in inspected['data']['contracts']:
                for ref in contract['evidence']:
                    if ref['kind'] != 'definition':
                        continue
                    evidence = repository.evidence('w_demo', ref['evidence_id'])
                    raw = repository.content('w_demo', evidence.content_artifact_id)
                    assert bytes_hash(raw) == ref['content_hash'] == evidence.content_hash
                    definition_hashes.append(evidence.content_hash)
            assert definition_hashes
            result = ipc(install, 'catalog.publish', body)
            assert result['ok'] and result['data']['active']
            release_id = result['data']['catalog_release_id']
            reply = client.get(BASE + '/catalog/releases/' + release_id)
            assert reply.status_code == 200
            with install.db.transaction(write=False) as c:
                release = Artifacts(install.db, c).get('w_demo', 'catalog_release', release_id, CatalogRelease)
            assert reply.json()['content_hash'] == release.content_hash
            assert content_hash('catalog_release', release.model_dump(mode='json')) == release.content_hash
            assert {metric.label for metric in release.metrics} == {'用电量', '期末读数', '记录数'}
            assert {metric.contract_id for metric in release.metrics} == set(release.contract_ids)
            assert set(release.contract_ids).isdisjoint(inspected['data']['draft']['contract_ids'])
            saved = hashes(r.path)
            assert original != active(r.path) == release_id
        with local_app(r) as (app, client, install):
            assert active(r.path) == release_id and hashes(r.path) == saved
            persisted_repo = IngestionRepository(install.db, install.auth, install.context())
            for contract in persisted_repo.contracts('w_demo', release.contract_ids):
                assert contract.confirmation == 'confirmed'
    record(record_property, r, fresh_import=True, stored_receipt_reused=False,
           definition_hashes=definition_hashes, catalog_id=release_id, release_hash=release.content_hash,
           restarted_immutable_hashes=saved, trusted_ipc_operations=['data.import','catalog.inspect','catalog.confirm','catalog.publish'])


def test_ipc_catalog_cas_one_winner(record_property):
    with runtime_data('catalog-cas') as r:
        with local_app(r) as (app, client, install):
            imported, inspected, body = review(install)
            with ThreadPoolExecutor(max_workers=2) as threads:
                replies = list(threads.map(lambda _: ipc(install, 'catalog.publish', body), range(2)))
            assert sum(reply['ok'] for reply in replies) == 1
            assert next(reply['error']['code'] for reply in replies if not reply['ok']) == 'version_conflict'
            winner = next(reply['data']['catalog_release_id'] for reply in replies if reply['ok'])
            assert active(r.path) == winner
            with persisted(r.path) as c:
                count = c.execute('SELECT count(*) FROM catalog_releases').fetchone()[0]
            assert count == 2
    record(record_property, r, winner_catalog_id=winner, catalog_count=count, losers=['version_conflict'], actual_transport='two native IPC clients')


def test_number_refresh_binding_boundary(record_property):
    with runtime_data('refresh-number') as r:
        with local_app(r) as (app, client, install):
            number = terminal(client, submit(client, 'storage-number', 'number').object_id)
            record_property('number_job_terminal', number.model_dump(mode='json'))
            assert number.state == 'completed' and number.outputs.document_id is None
            assert number.outputs.version_id is None and number.outputs.run_binding_id is None
            result = client.get(BASE + '/results/' + number.outputs.result_ids[0])
            assert result.status_code == 200 and result.json()['rows'] == ORACLE['expected_rows']
            job = terminal(client, submit(client, 'storage-refresh').object_id)
            record_property('dashboard_job_terminal', job.model_dump(mode='json'))
            assert job.state == 'completed' and job.outcome == 'answered', job.model_dump(mode='json')
            before = view(client, job)
            body = RefreshRequest(base_version_id=job.outputs.version_id,
                expected_binding_revision=before.binding_revision, target={'kind': 'same_snapshot'})
            endpoint = BASE + '/dashboards/' + job.outputs.document_id + '/refresh'
            response = client.post(endpoint, json=body.model_dump(mode='json'), headers={'Idempotency-Key': 'storage-refresh-run'})
            assert response.status_code == 202
            refreshed = terminal(client, response.json()['object_id'])
            assert refreshed.state == 'completed'
            after = view(client, refreshed)
            assert after.version == before.version and after.binding_revision == before.binding_revision + 1
            assert after.binding.binding_id != before.binding.binding_id
            assert after.results[0].object_id != before.results[0].object_id
            retry = client.post(endpoint, json=body.model_dump(mode='json'), headers={'Idempotency-Key': 'storage-refresh-run'})
            assert retry.status_code == 202 and retry.json()['object_id'] == refreshed.object_id
            with persisted(r.path) as c:
                versions = c.execute('SELECT count(*) FROM document_versions').fetchone()[0]
                recipes = c.execute('SELECT count(*) FROM query_recipes').fetchone()[0]
            assert versions == recipes == 1
    record(record_property, r, number_job=number.object_id, refresh_job=refreshed.object_id,
           version_count=versions, recipe_count=recipes, old_binding=before.binding.binding_id, new_binding=after.binding.binding_id)


def test_real_publication_fault_orphans(monkeypatch, record_property):
    with runtime_data('fault') as r:
        with local_app(r) as (app, client, install):
            baseline = terminal(client, submit(client, 'storage-fault-baseline').object_id)
            view(client, baseline)
            prior = hashes(r.path)
            publication = False
            triggered = []
            prepare = install.db.store.prepare
            def staged(raw):
                nonlocal publication
                ref = prepare(raw)
                if b'openbi/document_version/v1' in raw:
                    publication = True
                return ref
            def fault(stage):
                nonlocal publication
                if stage == 'before_commit' and publication:
                    publication = False
                    triggered.append(stage)
                    raise OSError('storage test-only publication fault')
            with monkeypatch.context() as patch:
                patch.setattr(install.db.store, 'prepare', staged)
                patch.setattr(install.db, 'fault', fault)
                failed = terminal(client, submit(client, 'storage-fault').object_id)
                wait(lambda: app.state.services.requests.scheduler.queue.unfinished_tasks == 0, 'scheduler drain')
            assert failed.state == 'failed' and failed.error.code == 'storage_unavailable'
            assert triggered == ['before_commit']
            after = hashes(r.path)
            assert all(after[key] == value for key, value in prior.items())
            with install.db.transaction(write=False) as c:
                a = Artifacts(install.db, c)
                orphaned = install.db.store.orphans(a.references())
                assert orphaned
                assert len(c.execute(select(m.document_versions)).mappings().all()) == 1
                rows = c.execute(select(m.artifacts).where(m.artifacts.c.kind.in_(
                    ['result_envelope','fact_set','run_binding','query_recipe','document_version']))).mappings().all()
                assert all(row['kind'] + ':' + row['artifact_id'] in prior for row in rows)
            for filename in orphaned:
                denied = client.get(BASE + '/results/' + filename.removesuffix('.json'))
                assert denied.status_code in (403,404,422)
                assert '38.00' not in denied.text
    record(record_property, r, failed_job=failed.object_id, error='storage_unavailable',
           fault_count=len(triggered), orphan_count=len(orphaned), prior_output_hashes=prior)


def test_revocation_before_real_publish(monkeypatch, record_property):
    with runtime_data('revocation') as r:
        with local_app(r) as (app, client, install):
            reached, release = Event(), Event()
            service = app.state.services.requests
            from openbi.execution.runner import QueryExecutor
            execute = QueryExecutor.execute
            observations = []
            def barrier(executor, *args, **kwargs):
                answer = execute(executor, *args, **kwargs)
                if executor.compiler.planner.repository.db is not install.db:
                    return answer
                assert answer.kind == 'ok' and answer.value.result.rows == ORACLE['expected_rows']
                observations.append(answer.value.result.object_id)
                reached.set()
                assert release.wait(30)
                return answer
            with monkeypatch.context() as patch:
                patch.setattr(QueryExecutor, 'execute', barrier)
                pending = submit(client, 'storage-revoke-before-publish')
                try:
                    assert reached.wait(60)
                    with install.db.transaction(write=False) as c:
                        old = install.auth.policy(c, 'w_demo')
                    raw = old.model_dump(mode='json')
                    raw.update(object_id='policy_integrated_revoked', version=old.version + 1)
                    for grant in raw['grants']:
                        if grant['actor_id'] == 'owner1':
                            grant['actions'] = [a for a in grant['actions'] if a != 'query']
                    raw['content_hash'] = content_hash('policy_release', raw)
                    published = ipc(install, 'policy.publish', PolicyPublishInput(base_policy_version=old.version,
                        policy=PolicyRelease.model_validate(raw)))
                    assert published['ok']
                finally:
                    release.set()
                job = terminal(client, pending.object_id)
                wait(lambda: service.scheduler.queue.unfinished_tasks == 0, 'scheduler drain')
            assert job.state == 'failed' and job.error.code == 'stale_authorization'
            response = client.get(BASE + '/results/' + observations[0])
            assert response.status_code in (403,404,409) and '38.00' not in response.text
            with persisted(r.path) as c:
                for table in ['document_versions','query_recipes']:
                    assert c.execute('SELECT count(*) FROM ' + table).fetchone()[0] == 0
                assert c.execute('SELECT count(*) FROM artifacts WHERE kind=?', ('run_binding',)).fetchone()[0] == 0
    record(record_property, r, failed_job=job.object_id, policy_version=old.version + 1,
           real_completed_query_result=observations[0], refused_result_status=response.status_code,
           barrier='after actual execution query; before storage atomic publication')


def test_current_policy_projection_and_admin_rejection(record_property):
    with runtime_data('current-policy') as r:
        with local_app(r) as (app, client, install):
            job = terminal(client, submit(client, 'storage-current-read').object_id)
            current = view(client, job)
            original = active(r.path)
            with install.db.transaction(write=False) as c:
                old = install.auth.policy(c, 'w_demo')
            raw = old.model_dump(mode='json')
            raw.update(object_id='policy_integrated_readonly', version=old.version + 1)
            for grant in raw['grants']:
                if grant['actor_id'] == 'owner1':
                    grant['actions'] = ['read']
                    grant['metric_ids'] = ['m_used']
            raw['content_hash'] = content_hash('policy_release', raw)
            assert ipc(install, 'policy.publish', PolicyPublishInput(base_policy_version=old.version,
                policy=PolicyRelease.model_validate(raw)))['ok']
            denied = ipc(install, 'catalog.inspect', CatalogInspectInput(draft_id='no_such_draft'))
            assert not denied['ok'] and denied['error']['code'] == 'access_denied'
            catalog = client.get(BASE + '/catalog/releases/' + original)
            assert catalog.status_code == 200
            assert [(x['metric_id'],x['label']) for x in catalog.json()['metrics']] == [('m_used','用电量')]
            assert '期末读数' not in catalog.text and '记录数' not in catalog.text
            guessed = client.get('/api/v1/workspaces/w_other/dashboards/' + job.outputs.document_id)
            assert guessed.status_code in (403,404) and '38.00' not in guessed.text
            stale = client.get(BASE + '/results/' + current.results[0].object_id)
            assert stale.status_code in (403,404,409) and '38.00' not in stale.text
            assert active(r.path) == original
    record(record_property, r, admin_refused=True, visible_metric_ids=['m_used'],
           denied_cross_workspace_status=guessed.status_code, stale_result_status=stale.status_code)


def test_corrupt_migration_refuses_default_app(record_property):
    with runtime_data('migration') as r:
        with local_app(r) as (app, client, install):
            saved = hashes(r.path)
        database = r.path / 'state.sqlite3'
        with sqlite3.connect(database) as c:
            c.execute('PRAGMA user_version=999')
        corrupt = bytes_hash(database.read_bytes())
        from openbi.api.app import create_app
        with pytest.raises(Exception) as error:
            create_app(settings=r.settings)
        assert str(error.value) in ('unsupported_schema_version', 'storage_unavailable', 'init_failed')
        assert bytes_hash(database.read_bytes()) == corrupt and hashes(r.path) == saved
        assert not (r.path / 'admin.sock').exists()
    record(record_property, r, migration_rejected=True, corrupted_database_preserved_hash=corrupt,
           readiness_entered=False, immutable_artifacts_preserved=saved)
