"""Closeout regressions over strict native roots and real default services."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import pytest
from sqlalchemy import select
from application.default_app import (PRODUCT, runtime_data, local_app, normal_server, wait_job,
    submit, get_view, record_safe, output_hashes)
from openbi.application.configuration_bindings import register_configuration_bindings, read_configuration_bindings
from openbi.config.settings import RuntimeSettings
from openbi.domain.contracts import (CatalogApproval, CatalogInspectInput, CatalogPublishInput,
    ImportInput, PolicyPublishInput, PolicyRelease, ResourceRegisterInput, WorkspaceCreateInput)
from openbi.domain.hashing import bytes_hash, canonical_json, content_hash
from openbi.runtime.admin_cli import validate_reply
from openbi.storage import models as m
from openbi.storage.errors import StateError


@dataclass
class StrictRuntime:
    original: object
    settings: RuntimeSettings

    @property
    def path(self): return Path(self.settings.data_dir)
    @property
    def url(self): return self.original.url
    @property
    def observations(self): return self.original.observations
    def check(self): return self.original.check()


@contextmanager
def strict_runtime(name, external):
    with runtime_data(name, external) as runtime:
        inputs = runtime.path / 'inputs'
        inputs.mkdir(mode=0o700)
        state = runtime.path / 'state'
        state.mkdir(mode=0o700)
        mapping = runtime.settings.to_mapping()
        mapping.update(data_dir=str(state), allowed_resource_roots=[str(inputs)])
        yield StrictRuntime(runtime, RuntimeSettings.from_mapping(mapping))


def dispatch(local, operation, request, workspace='w_parcel'):
    # The actual storage verified install identity and current session are used;
    # transport coverage is supplied by the frozen data_admin_real case.
    channel = local.installation.channel
    from openbi.policy.identity import PeerIdentity
    identity = local.installation.identity
    reply = channel.dispatcher.dispatch(operation, request.model_dump(mode='json'),
        PeerIdentity(identity.uid, identity.actor_id, identity.instance_nonce),
        session_id=local.installation.admin_ref, workspace_id=workspace)
    return validate_reply(operation, reply)


def test_strict_default_start_restart(tmp_path, record_property):
    with strict_runtime('closeout-strict-default', tmp_path) as runtime:
        roots = list(runtime.settings.allowed_resource_roots)
        for turn in range(2):
            with normal_server(runtime) as (receipt, client):
                assert client.get('/health/ready').status_code == 200
                job = wait_job(client, submit(client, key='strict-default-query').object_id)
                assert job.state == 'completed'
                view = get_view(client, job)
                assert view.results[0].rows == [['38.00']]
                if turn == 0:
                    prior = view.model_dump(mode='json')
                else:
                    assert view.model_dump(mode='json') == prior
        assert runtime.settings.allowed_resource_roots == roots
        assert not (runtime.path / 'inputs').exists()
        prepared = Path(roots[0]) / 'builtin/energy-demo'
        assert (prepared / 'pack.yaml').is_file()
        assert list((prepared / 'analysis').rglob('*.duckdb'))
        record_safe(record_property, {'strict_roots_unchanged': True, 'normal_starts': 2,
            'actual_rows': [['38.00']], 'saved_view_after_restart_equal': True,
            'analysis_staged_from_committed_storage_bytes': True, **runtime.observations})


@pytest.mark.parametrize('transport', ['http', 'ipc'])
def test_generic_binding_explicit_publish(tmp_path, record_property, transport):
    with strict_runtime('closeout-generic-' + transport, tmp_path) as runtime:
        refs = [{'workspace_id': 'w_parcel', 'manifest_ref': 'manifest_parcel',
                 'configuration_ref': 'configuration_parcel'}]
        registered = register_configuration_bindings(runtime.settings, refs)
        assert register_configuration_bindings(runtime.settings, refs) == registered
        source = PRODUCT / 'samples/parcel-demo'
        target = Path(runtime.settings.allowed_resource_roots[0]) / 'generic-input'
        shutil.copytree(source, target)
        manifest = json.loads((target / 'pack.yaml').read_text())
        for directory in [target, *[p for p in target.rglob('*') if p.is_dir()]]:
            directory.chmod(0o700)
        for path in target.rglob('*'):
            if path.is_file(): path.chmod(0o600)
        with local_app(runtime) as local:
            assert local.installation.configurations[('w_parcel', 'manifest_parcel')] == 'configuration_parcel'
            assert dispatch(local, 'workspace.create', WorkspaceCreateInput(workspace_id='w_parcel',
                label='Independent generic input', kind='private'))['ok']
            for ref, path, kind in [('parcel_data', target / manifest['files'][0]['relative_path'], 'csv'),
                    ('manifest_parcel', target / 'pack.yaml', 'manifest'),
                    ('configuration_parcel', target / 'semantic/catalog.json', 'manifest')]:
                assert dispatch(local, 'resource.register', ResourceRegisterInput(resource_id=ref,
                    workspace_id='w_parcel', kind=kind, absolute_path=str(path),
                    expected_file_hash=bytes_hash(path.read_bytes())))['ok']
            request = ImportInput(resource_ref='parcel_data', manifest_ref='manifest_parcel')
            base = '/api/v1/workspaces/w_parcel'
            if transport == 'http':
                response = local.client.post(base + '/imports', json=request.model_dump(mode='json'))
                assert response.status_code == 201, response.text
                imported = response.json()
            else:
                reply = dispatch(local, 'data.import', request)
                assert reply['ok'], reply
                imported = reply['data']
            with local.installation.db.transaction(write=False) as connection:
                row = connection.execute(select(m.workspaces).where(m.workspaces.c.workspace_id == 'w_parcel')).mappings().one()
                assert row['active_catalog_id'] is None
            raw = manifest['policy_template']
            raw.update(workspace_id='w_parcel', object_id='policy_generic', version=2)
            raw['content_hash'] = content_hash('policy_release', raw)
            assert dispatch(local, 'policy.publish', PolicyPublishInput(base_policy_version=1,
                policy=PolicyRelease.model_validate(raw)))['ok']
            reviewed = dispatch(local, 'catalog.inspect', CatalogInspectInput(draft_id=imported['catalog_draft_id']))
            assert reviewed['ok'] and reviewed['data']['diagnostics'] == [], reviewed
            review = reviewed['data']
            assert all(c['confirmation'] == 'draft' for c in review['contracts'])
            approved = dispatch(local, 'catalog.confirm', CatalogApproval(draft_id=review['draft']['draft_id'],
                draft_hash=review['draft']['content_hash'], contract_ids=review['draft']['contract_ids'],
                evidence_ids=sorted({e['evidence_id'] for c in review['contracts'] for e in c['evidence']}),
                decision='confirm', note='Explicit independent review of generic names and contracts'))
            assert approved['ok'], approved
            publish = CatalogPublishInput(draft_id=imported['catalog_draft_id'],
                confirmation_id=approved['data']['confirmation_id'], base_catalog_release_id=None)
            response = local.client.post(base + '/catalog/releases', json=publish.model_dump(mode='json'))
            assert response.status_code == 201, response.text
            catalog = response.json()
            assert {metric['metric_id'] for metric in catalog['metrics']} == {'m_parcels', 'm_receipts'}
            assert all(metric['label'] for metric in catalog['metrics'])
            from openbi.storage.repositories import envelope
            payload = {'intent': 'query', 'metric_ids': ['m_parcels'], 'dimension_ids': [], 'filters': [],
                'time': {'field_dimension_id': 'd_delivery_date', 'start': '2026-08-01',
                         'end': '2026-08-02', 'timezone': 'UTC'},
                'operator': 'sum', 'display': 'number'}
            body = {**envelope('request_submission', 'req_generic', 'w_parcel'), 'mode': 'structured',
                'payload': {'proposal': {**envelope('request_proposal', 'prop_generic', 'w_parcel'), **payload}},
                'locale': 'zh-CN', 'output_mode': 'number'}
            answer = local.client.post(base + '/requests', json=body, headers={'Idempotency-Key': 'generic-query'})
            assert answer.status_code == 202, answer.text
            from application.default_app import wait_for
            def completed():
                result = local.client.get(base + '/jobs/' + answer.json()['object_id']).json()
                return result if result['state'] in {'completed', 'failed'} else None
            result = wait_for(completed, 'real generic query')
            assert result['state'] == 'completed', result
            response = local.client.get(base + '/results/' + result['outputs']['result_ids'][0])
            assert response.status_code == 200 and response.json()['rows'] == [[17]]
            # A changed configuration is refused by the registered byte hash,
            # before import can alter the published graph.
            config = target / 'semantic/catalog.json'
            config.write_bytes(config.read_bytes() + b' ')
            hashes = output_hashes(local.installation.db)
            refused = local.client.post(base + '/imports', json=request.model_dump(mode='json'))
            assert refused.status_code == 409 and refused.json()['error']['code'] == 'stale_source'
            assert output_hashes(local.installation.db) == hashes
            config.write_bytes(config.read_bytes()[:-1])
            observed = {'import_entry': 'http' if transport == 'http' else 'protected_dispatcher',
                'native_IPC_transport_executed_by_this_case': False, 'explicit_confirm_publish': True,
                'actual_rows': [[17]], 'metric_names': [m['label'] for m in catalog['metrics']],
                'changed_configuration_refused': True, 'snapshot_id': imported['source_snapshot_id']}
        with local_app(runtime) as restarted:
            response = restarted.client.post(base + '/imports', json=request.model_dump(mode='json'))
            assert response.status_code == 201 and response.json()['reused']
            assert response.json()['source_snapshot_id'] == imported['source_snapshot_id']
        record_safe(record_property, {**runtime.observations, **observed, 'binding_and_import_reused_after_restart': True})


@pytest.mark.parametrize('invalid', ['extra_path', 'bad_id', 'duplicate', 'same_ref', 'unsafe_mode', 'symlink'])
def test_configuration_binding_refusal(tmp_path, invalid):
    with strict_runtime('closeout-binding-' + invalid, tmp_path) as runtime:
        rows = [{'workspace_id': 'w_new', 'manifest_ref': 'res_manifest', 'configuration_ref': 'res_config'}]
        if invalid == 'extra_path': rows[0]['path'] = 'inputs/configuration.json'
        if invalid == 'bad_id': rows[0]['workspace_id'] = '../outside'
        if invalid == 'duplicate': rows.append(dict(rows[0]))
        if invalid == 'same_ref': rows[0]['configuration_ref'] = rows[0]['manifest_ref']
        if invalid in {'unsafe_mode', 'symlink'}:
            register_configuration_bindings(runtime.settings, rows)
            target = runtime.path / 'configuration-bindings.json'
            if invalid == 'unsafe_mode': target.chmod(0o644)
            else:
                renamed = target.with_name('existing-bindings.json')
                target.rename(renamed)
                target.symlink_to(renamed)
            with pytest.raises(StateError, match='unsafe_data_dir'):
                read_configuration_bindings(runtime.path)
            if invalid == 'unsafe_mode': target.chmod(0o600)
            else:
                target.unlink()
                renamed.rename(target)
        else:
            with pytest.raises((ValueError, StateError)):
                register_configuration_bindings(runtime.settings, rows)
            assert not (runtime.path / 'configuration-bindings.json').exists()
