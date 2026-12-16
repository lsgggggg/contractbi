"""Integrated onboarding cases: uninjected application app, storage stores/IPC and execution SQL."""
from copy import deepcopy
import csv
import hashlib
import json
import os
from pathlib import Path
import stat
from uuid import uuid4

import pytest

from real_app import (BASE, PRODUCT, ORACLE, authenticate, artifact, confirm, copy_pack,
    current_policy, installation_snapshot, ipc, local_app, normal_server, pack,
    policy, private_credentials, published, query, record_safe, register, runtime_data, stored,
    observe_driver, export_graph)
from openbi.domain.contracts import (CatalogRelease, ConnectionSpec, ContractRecord,
    EvidenceRecord, ImportInput, SessionCreateInput, SourceSnapshot, WorkspaceCreateInput)
from openbi.domain.hashing import bytes_hash, canonical_json
from openbi.policy.identity import PermissionGate
from openbi.policy.session import FileSecretStore
from openbi.runtime.admin_cli import call
from openbi.runtime.processes import identity
from openbi.connections.duckdb_source import controlled_database
from variations import construct


def test_real_storage_import_graph(tmp_path, record_property):
    with runtime_data('onboarding-real-import-graph', tmp_path) as runtime:
        with local_app(runtime) as local:
            assert type(local.installation.secrets) is FileSecretStore
            before = installation_snapshot(runtime.path)
            receipt = before['receipt']
            source = stored(local, 'w_demo', 'source_snapshot', receipt['source_snapshot_id'], SourceSnapshot)
            assert sum(t.row_count for t in source.tables) == 15
            assert source.content_hash == 'sha256:280e6434ca9f11c4573fd4ffa703274d9d6565b9f1e290b70b4ef982ee747586'
            release = stored(local, 'w_demo', 'catalog_release', before['active_catalog_id'], CatalogRelease)
            definitions = []
            for cid in release.contract_ids:
                contract = stored(local, 'w_demo', 'contract_record', cid, ContractRecord)
                assert contract.confirmation == 'confirmed'
                definition = next(ref for ref in contract.evidence if ref.kind == 'definition')
                record = local.installation.administration.services(local.installation.context()).catalog.repository.evidence(
                    'w_demo', definition.evidence_id)
                raw = local.installation.administration.services(local.installation.context()).catalog.repository.content(
                    'w_demo', record.content_artifact_id)
                assert bytes_hash(raw) == definition.content_hash == record.content_hash
                definitions.append({'evidence_id': record.evidence_id, 'content_hash': record.content_hash})
            assert {m.metric_id: m.label for m in release.metrics} == {
                'm_used': '用电量', 'm_meter_end': '期末读数', 'm_rows': '记录数'}
            downstream = export_graph(local, 'w_demo', receipt, release.object_id, 'energy-demo')
            trace = observe_driver(local, tmp_path, 'onboarding-real-import-graph')
            answers = []
            for number in range(1, 15):
                expected = ORACLE['questions'][f'Q{number:02d}']
                if expected['actor_id'] == 'reader_a':
                    sid = ipc(local, 'session.create', SessionCreateInput(workspace_id='w_demo',
                        identity_mode='synthetic', actor_id='reader_a'))['data']['session_file_ref']
                    authenticate(local.client, local.installation.secrets.get(sid), runtime.url)
                answers.append(query(local.client, 'w_demo', expected['proposal'], expected, trace=trace))
            authenticate(local.client, local.installation.secrets.get(local.installation.admin_ref), runtime.url)
            expected = ORACLE['questions']['Q16']
            answers.append(query(local.client, 'w_demo', expected['proposal'], expected, trace=trace))
            assert installation_snapshot(runtime.path) == before
        with local_app(runtime) as restarted:
            assert installation_snapshot(runtime.path) == before
            reused = ipc(restarted, 'data.import', ImportInput(resource_ref='res_data', manifest_ref='res_manifest'))
            assert reused['ok'] and reused['data']['reused']
            assert reused['data']['source_snapshot_id'] == source.object_id
            assert reused['data']['catalog_draft_id'] == receipt['catalog_draft_id']
            runtime.check()
        observed = {'before': before, 'restart_equal': True, 'source_hash': source.content_hash,
                    'source_rows': 15, 'definition_refs': definitions, 'queries': answers,
                    'query_oracle': 'Q01-Q14/Q16 independent signed onboarding oracle',
                    'reused_receipt': reused['data'], 'downstream': downstream,
                    'Q16_driver_analysis_calls': 0}
    record_safe(record_property, {**runtime.observations, **observed})


def test_real_storage_base_cas(tmp_path, record_property):
    with runtime_data('onboarding-real-base-cas', tmp_path) as runtime:
        with local_app(runtime) as local:
            before = installation_snapshot(runtime.path)
            request, reviewed = confirm(local, before['receipt'])
            request = request.model_copy(update={'base_catalog_release_id': before['active_catalog_id']})
            first = ipc(local, 'catalog.publish', request)
            assert first['ok'] and first['data']['active']
            after = installation_snapshot(runtime.path)
            second = ipc(local, 'catalog.publish', request)
            assert not second['ok'] and second['error']['code'] == 'version_conflict', second
            assert installation_snapshot(runtime.path) == after
            assert after['active_catalog_id'] == first['data']['catalog_release_id'] != before['active_catalog_id']
            release = stored(local, 'w_demo', 'catalog_release', after['active_catalog_id'], CatalogRelease)
            assert set(release.contract_ids).isdisjoint(reviewed['draft']['contract_ids'])
            assert {m.contract_id for m in release.metrics} == set(release.contract_ids)
            answer = query(local.client, 'w_demo', ORACLE['questions']['Q01']['proposal'], ORACLE['questions']['Q01'])
            observed = {'old_active': before['active_catalog_id'], 'publish': first['data'],
                        'stale_base_error': second['error']['code'], 'failed_publish_preserves_graph': True,
                        'metric_names_bound_final_contracts': True, 'query': answer}
    record_safe(record_property, {**runtime.observations, **observed})


def test_real_storage_policy_recheck(tmp_path, record_property):
    with runtime_data('onboarding-real-policy-recheck', tmp_path) as runtime:
        with local_app(runtime) as local:
            before = installation_snapshot(runtime.path)
            request, _ = confirm(local, before['receipt'])
            request = request.model_copy(update={'base_catalog_release_id': before['active_catalog_id']})
            old_context = local.installation.context()
            approved = installation_snapshot(runtime.path)
            stale_service = local.installation.administration.services(old_context)
            old = current_policy(runtime.path)
            removed = deepcopy(old)
            removed['grants'] = [g for g in old['grants'] if g['actions'] == ['admin']]
            changed = policy(local, 'w_demo', removed, old['version'])
            denial = stale_service.catalog.publish_catalog_request(request, old_context)
            assert denial.kind == 'error' and denial.error.code == 'stale_authorization', denial
            current = ipc(local, 'catalog.publish', request)
            assert not current['ok'] and current['error']['code'] in {'access_denied', 'invalid_contract'}, current
            after = installation_snapshot(runtime.path)
            assert after['active_catalog_id'] == before['active_catalog_id']
            assert after['confirmed_contract_ids'] == before['confirmed_contract_ids']
            assert after['immutable_hashes'] == approved['immutable_hashes']
            rejected_read = local.client.get(BASE + '/catalog/releases/' + before['active_catalog_id'])
            assert rejected_read.status_code == 403
            observed = {'policy_receipt': changed, 'old_context_error': denial.error.code,
                        'current_publish_error': current['error']['code'], 'read_status': 403,
                        'active_and_immutable_data_preserved': True}
    record_safe(record_property, {**runtime.observations, **observed})


def test_real_admin_ipc(tmp_path, record_property):
    with runtime_data('onboarding-real-admin-ipc', tmp_path) as runtime:
        with normal_server(runtime) as (receipt, client):
            store = runtime.path / 'secrets'
            assert PermissionGate().require(store)['effective_isolation']
            bootstrap = json.loads((store / 'bootstrap.json').read_text())
            client.cookies.clear()
            client.headers.pop('X-CSRF-Token', None)
            exchanged = client.post('/session/local', json={'bootstrap_token': bootstrap['bootstrap_token']})
            assert exchanged.status_code == 200
            assert 'httponly' in exchanged.headers['set-cookie'].lower()
            assert 'samesite=strict' in exchanged.headers['set-cookie'].lower()
            assert client.post('/session/local', json={'bootstrap_token': bootstrap['bootstrap_token']}).status_code == 403
            admin = private_credentials(runtime.path)
            authenticate(client, admin, runtime.url)
            reference = json.loads((store / 'installation.json').read_text())['admin_session_ref']
            imported = call('data.import', {'resource_ref': 'res_data', 'manifest_ref': 'res_manifest'},
                data_dir=runtime.path, workspace='w_demo', session_id=reference, timeout=70)
            assert imported['ok'] and imported['data']['reused']
            inspected = call('catalog.inspect', {'draft_id': imported['data']['catalog_draft_id']},
                data_dir=runtime.path, workspace='w_demo', session_id=reference)
            assert inspected['ok'] and inspected['data']['diagnostics'] == []
            # OS peer transport is real; invalid installation identity is denied.
            from openbi.runtime.lifecycle import instance
            info, _ = instance(runtime.path)
            payload = {'operation': 'workspace.create', 'input': WorkspaceCreateInput(workspace_id='w_bad_nonce',
                label='Rejected synthetic input', kind='private').model_dump(mode='json'),
                'instance_nonce': 'incorrect', 'workspace_id': 'w_demo', 'session_id': reference}
            child = __import__('subprocess').run([__import__('sys').executable, '-m', 'openbi.runtime.ipc_client'],
                cwd=runtime.path, input=canonical_json(payload).decode() + '\n', text=True,
                capture_output=True, timeout=10)
            assert child.returncode == 0
            rejected = json.loads(child.stdout)
            assert not rejected['ok'] and rejected['error']['code'] == 'access_denied'
            paths = [store / 'bootstrap.json', store / (reference + '.json'), runtime.path / 'admin.sock']
            assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 and p.stat().st_uid == os.geteuid()
                       and PermissionGate.acl_state(p)['status'] == 'empty' for p in paths)
            public = json.dumps({'import': imported, 'inspect': inspected,
                'health': client.get('/health/ready').json(), 'refused': rejected})
            assert all(secret not in public for secret in [bootstrap['bootstrap_token'],
                admin.cookie_token, admin.csrf_token, info['nonce']]), 'public responses leaked a private credential'
            answer = query(client, 'w_demo', ORACLE['questions']['Q01']['proposal'], ORACLE['questions']['Q01'])
            observed = {'normal_server_pid': receipt.pid, 'import': imported['data'], 'query': answer,
                        'bootstrap_exchange': 200, 'bootstrap_replay': 403, 'wrong_nonce': 'access_denied',
                        'native_modes': ['0o600'] * 3, 'secrets_absent_public': True}
        assert not identity(receipt.pid)
        observed['normal_server_stopped'] = True
    record_safe(record_property, {**runtime.observations, **observed})


def test_real_nonenergy_external_input(tmp_path, record_property):
    sources = {str(p.relative_to(PRODUCT)): bytes_hash(p.read_bytes()) for p in (PRODUCT / 'src/openbi').rglob('*.py')}
    with runtime_data('onboarding-real-nonenergy', tmp_path) as runtime:
        with local_app(runtime) as local:
            directory = copy_pack(runtime, 'parcel-demo', 'unrelated-delivery')
            manifest = json.loads((directory / 'pack.yaml').read_text())
            # Different physical file/columns, explicitly configured outside product.
            declaration = manifest['files'][0]
            original = directory / declaration['relative_path']
            raw = original.read_text()
            headers = raw.splitlines()[0].split(',')
            renamed = ['branch_key', 'event_day', 'item_count']
            data = directory / 'data-spec/unrelated_delivery.csv'
            data.write_text(','.join(renamed) + '\n' + '\n'.join(raw.splitlines()[1:]) + '\n')
            declaration.update(relative_path='data-spec/unrelated_delivery.csv', sha256=hashlib.sha256(data.read_bytes()).hexdigest())
            for column in manifest['columns']:
                column['physical_name'] = dict(zip(headers, renamed))[column['physical_name']]
            (directory / 'pack.yaml').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
            manifest = pack(local, 'w_external_parcel', directory, data=data)
            receipt, reviewed, released = published(local, 'w_external_parcel', manifest)
            assert 'tenant' not in data.read_text().lower()
            source = stored(local, 'w_external_parcel', 'source_snapshot', receipt['source_snapshot_id'], SourceSnapshot)
            assert sum(t.row_count for t in source.tables) == 4
            assert source.tables[0].physical_name == 'unrelated_delivery'
            baseline = ORACLE['questions']['Q01']['proposal']
            proposal = {**baseline, 'metric_ids': ['m_parcels'], 'dimension_ids': [], 'filters': [],
                'time': {'field_dimension_id': 'd_delivery_date', 'start': '2026-08-01', 'end': '2026-08-02', 'timezone': 'UTC'},
                'operator': 'sum'}
            expected = {'expected_outcome': 'answered', 'expected_rows': [[ORACLE['parcel']['all']]],
                'expected_columns': [{'field_id': 'value', 'label': '配送件数', 'logical_type': 'integer', 'nullable': True, 'unit': '件'}],
                'completeness': {'status': 'complete', 'expected_entities': None, 'observed_entities': None,
                                 'missing_cells': 0, 'reason_code': None},
                'cell_quality': [{'row_index': 0, 'field_id': 'value', 'status': 'complete'}]}
            answer = query(local.client, 'w_external_parcel', proposal, expected)
            downstream = export_graph(local, 'w_external_parcel', receipt, released['catalog_release_id'], 'parcel-renamed')
            reused = ipc(local, 'data.import', ImportInput(resource_ref='res_data', manifest_ref='res_manifest'), 'w_external_parcel')
            assert reused['ok'] and reused['data']['reused']
            observed = {'receipt': receipt, 'publish': released, 'source_hash': source.content_hash,
                        'rows': 4, 'no_tenant_column': True, 'renamed_physical_inputs': True, 'query': answer,
                        'downstream': downstream}
    assert sources == {str(p.relative_to(PRODUCT)): bytes_hash(p.read_bytes()) for p in (PRODUCT / 'src/openbi').rglob('*.py')}
    record_safe(record_property, {**runtime.observations, **observed, 'product_sources_unchanged': True})


@pytest.mark.parametrize('case_id', [f'V{i}' for i in range(1, 9)])
def test_real_variation(case_id, tmp_path, record_property, monkeypatch):
    independent = json.loads((PRODUCT / 'tests/fixtures/onboarding/variations' / (case_id + '.json')).read_text())
    with runtime_data('onboarding-real-' + case_id.lower(), tmp_path) as runtime:
        if case_id == 'V7':
            mapping = runtime.settings.to_mapping()
            mapping['query']['max_rows'] = 2
            runtime.settings = type(runtime.settings).from_mapping(mapping)
        with local_app(runtime) as local:
            trace = observe_driver(local, tmp_path, 'onboarding-real-' + case_id.lower())
            before = installation_snapshot(runtime.path)
            directory = runtime.path / 'inputs' / case_id.lower()
            if case_id == 'V8':
                from dataclasses import replace
                from fixtures import source_inputs, LIMITS
                from openbi.domain.contracts import PhysicalColumn
                directory = copy_pack(runtime, 'energy-demo', 'v8')
                connection, tables = source_inputs()
                expanded = []
                for item in tables:
                    if item.table.table_id == 't_energy':
                        hidden = PhysicalColumn(column_id='f_secret', physical_name='secret_cost', logical_type='decimal', nullable=False)
                        item = replace(item, table=item.table.model_copy(update={'columns': [*item.table.columns, hidden]}),
                            rows=tuple({**row, 'f_secret': '999.00'} for row in item.rows))
                    expanded.append(item)
                data = directory / 'physical.duckdb'
                controlled_database('write', data, tuple(expanded), LIMITS)
                manifest = pack(local, 'w_v8', directory, data=data, kind='duckdb')
            else:
                construct(case_id, directory)
                manifest = pack(local, 'w_' + case_id.lower(), directory)
            workspace = 'w_' + case_id.lower()
            imported = ipc(local, 'data.import', ImportInput(resource_ref='res_data', manifest_ref='res_manifest'), workspace)
            if case_id == 'V2':
                assert not imported['ok'] and imported['error']['code'] == 'import_rejected', imported
                observed = {'import_error': imported['error']['code'], 'no_committed_graph': True}
                with local.installation.db.transaction(write=False) as c:
                    assert local.installation.administration.services(local.installation.context(workspace)).imports.repository.imported(
                        workspace, manifest['pack_id'], manifest['pack_version'], bytes_hash((directory / 'pack.yaml').read_bytes())) is None
            else:
                assert imported['ok'], imported
                policy(local, workspace, manifest['policy_template'])
                if case_id == 'V3':
                    review = ipc(local, 'catalog.inspect', __import__('openbi.domain.contracts', fromlist=['CatalogInspectInput']).CatalogInspectInput(
                        draft_id=imported['data']['catalog_draft_id']), workspace)
                    assert review['ok'] and 'invalid_contract' in review['data']['diagnostics'], review
                    from openbi.domain.contracts import CatalogApproval
                    draft = review['data']['draft']
                    approval = CatalogApproval(draft_id=draft['draft_id'], draft_hash=draft['content_hash'],
                        contract_ids=draft['contract_ids'], evidence_ids=sorted({e['evidence_id']
                            for c in review['data']['contracts'] for e in c['evidence']}), decision='confirm', note='Invalid unit negative input')
                    refused = ipc(local, 'catalog.confirm', approval, workspace)
                    assert not refused['ok'] and refused['error']['code'] == 'invalid_contract'
                    observed = {'import': imported['data'], 'diagnostics': review['data']['diagnostics'],
                                'confirm_error': refused['error']['code'], 'published': False}
                else:
                    request, reviewed = confirm(local, imported['data'], workspace)
                    released = ipc(local, 'catalog.publish', request, workspace)
                    assert released['ok'], released
                    source = stored(local, workspace, 'source_snapshot', imported['data']['source_snapshot_id'], SourceSnapshot)
                    if case_id == 'V8':
                        assert all(col.physical_name != 'secret_cost' for table in source.tables for col in table.columns)
                        assert source.content_hash == 'sha256:280e6434ca9f11c4573fd4ffa703274d9d6565b9f1e290b70b4ef982ee747586'
                    proposals = independent['proposal'] if isinstance(independent['proposal'], list) else [independent['proposal']]
                    expectations = [independent['expected']['count'], independent['expected']['sum']] if case_id == 'V6' else [independent['expected']]
                    answers = [query(local.client, workspace, proposal, expected, trace=trace) for proposal, expected in zip(proposals, expectations)]
                    observed = {'import': imported['data'], 'publish': released['data'], 'queries': answers,
                                'source_hash': source.content_hash, 'hidden_column_in_snapshot': False if case_id == 'V8' else None}
                    if case_id == 'V8':
                        from openbi.execution.runner import QueryExecutor
                        original_execute = QueryExecutor.execute
                        def hidden_attack(executor, bundle, context, cancellation):
                            return original_execute(executor, bundle.model_copy(update={
                                'sql_template': 'SELECT secret_cost FROM station_day'}), context, cancellation)
                        with monkeypatch.context() as patch:
                            patch.setattr(QueryExecutor, 'execute', hidden_attack)
                            attack = query(local.client, workspace, proposals[0], {
                                'expected_outcome': 'rejected', 'error': independent['expected']['guard_attack']['error']}, trace=trace)
                        observed['guard_attack'] = {**attack, 'driver_analysis_calls': 0}
            assert installation_snapshot(runtime.path) == before
            runtime.check()
    record_safe(record_property, {**runtime.observations, 'variation': case_id, **observed})


def test_real_http_operations(tmp_path, record_property):
    with runtime_data('onboarding-real-five-http', tmp_path) as runtime:
        with local_app(runtime) as local:
            before = installation_snapshot(runtime.path)
            request, review = confirm(local, before['receipt'])
            snapshot = stored(local, 'w_demo', 'source_snapshot', before['source_snapshot_id'], SourceSnapshot)
            spec = stored(local, 'w_demo', 'connection_spec', snapshot.connection_id, ConnectionSpec)
            spec = spec.model_copy(update={'object_id': 'connection_onboarding_http'})
            create = local.client.post(BASE + '/connections', json=spec.model_dump(mode='json'))
            assert create.status_code == 201
            imported = local.client.post(BASE + '/imports', json={'resource_ref': 'res_data', 'manifest_ref': 'res_manifest'})
            assert imported.status_code == 201 and imported.json()['reused']
            request = request.model_copy(update={'base_catalog_release_id': before['active_catalog_id']})
            release = local.client.post(BASE + '/catalog/releases', json=request.model_dump(mode='json'))
            assert release.status_code == 201
            read = local.client.get(BASE + '/catalog/releases/' + release.json()['object_id'])
            assert read.status_code == 200
            source = local.client.get(BASE + '/sources/' + snapshot.connection_id + '/snapshots/' + snapshot.object_id)
            assert source.status_code == 200 and source.json()['object_id'] == snapshot.object_id
            sid = ipc(local, 'session.create', SessionCreateInput(workspace_id='w_demo', identity_mode='synthetic', actor_id='reader_a'))['data']['session_file_ref']
            authenticate(local.client, local.installation.secrets.get(sid), runtime.url)
            projected = local.client.get(BASE + '/catalog/releases/' + release.json()['object_id'])
            assert projected.status_code == 200
            assert {row['metric_id'] for row in projected.json()['metrics']} == {'m_used'}
            assert '期末读数' not in projected.text and 'f_meter' not in projected.text
            for method, path, body in [('post', '/connections', spec.model_dump(mode='json')),
                ('post', '/imports', {'resource_ref': 'res_data', 'manifest_ref': 'res_manifest'}),
                ('post', '/catalog/releases', request.model_dump(mode='json')),
                ('get', '/sources/' + snapshot.connection_id + '/snapshots/' + snapshot.object_id, None)]:
                response = local.client.request(method, BASE + path, json=body) if body else local.client.get(BASE + path)
                assert response.status_code == 403
            expected = ORACLE['questions']['Q14']
            answer = query(local.client, 'w_demo', expected['proposal'], expected)
            observed = {'five_http_success_statuses': [201, 201, 201, 200, 200],
                'reader_allowed_metrics': ['m_used'], 'hidden_metric_names_absent': True,
                'management_synthetic_statuses': [403] * 4, 'reader_query': answer}
    record_safe(record_property, {**runtime.observations, **observed})
