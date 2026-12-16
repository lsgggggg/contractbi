"""The CLI imports an independent CSV, confirms its contract, and queries it."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import stat
from uuid import uuid4

import httpx

from application.default_app import authenticate, wait_for
from openbi.config.settings import load_settings
from openbi.domain.hashing import content_hash
from openbi.models.compatible_http import CompatibleHTTP
from openbi.policy.session import SessionCredentials
from openbi.runtime.lifecycle import write_private
from tests.support.runtime.showcase import DemoProcess, ROOT, native_state


def test_cli_import_parcel_csv():
    with native_state() as data:
        pack = data / 'parcel-demo'
        shutil.copytree(ROOT / 'samples/parcel-demo', pack)
        server = DemoProcess(data)
        workspace = 'w_parcel'
        config = data / 'settings.json'
        server.cli('init-config', '--data-dir', str(data), '--port', str(server.port),
                   '--output', str(config))
        assert stat.S_IMODE(config.stat().st_mode) == 0o600
        write_private(data / 'configuration-bindings.json', {'format_version': 1, 'bindings': [
            dict(workspace_id=workspace, manifest_ref='res_manifest', configuration_ref='res_configuration')
        ]})
        started = server.cli('up', '--config', str(config), '--detach', '--wait-ready')
        server.pid = started['data']['pid']
        url = started['data']['url']
        inputs = data / 'input.json'
        credentials = data / 'parcel-session.json'

        def admin(command, verb, value, *options):
            write_private(inputs, value)
            session = ('--session-file', str(credentials)) if credentials.exists() else ()
            return server.cli(command, verb, '--data-dir', str(data), '--workspace', workspace,
                              '--input', str(inputs), *session, *options)['data']

        manifest = json.loads((pack / 'pack.yaml').read_text())
        try:
            receipt = admin('workspace', 'create', {
                'workspace_id': workspace, 'label': 'Parcel deliveries', 'kind': 'private'})
            admin('session', 'create', {'workspace_id': workspace, 'identity_mode': 'local_owner'},
                  '--credentials-out', str(credentials))
            for ref, location, kind in (
                ('res_manifest', pack / 'pack.yaml', 'manifest'),
                ('res_configuration', pack / 'semantic/catalog.json', 'manifest'),
                ('res_data', pack / manifest['files'][0]['relative_path'], 'csv'),
            ):
                admin('resource', 'register', {'resource_id': ref, 'workspace_id': workspace,
                      'kind': kind, 'absolute_path': str(location),
                      'expected_file_hash': 'sha256:' + sha256(location.read_bytes()).hexdigest()})
            import_request = {'resource_ref': 'res_data', 'manifest_ref': 'res_manifest'}
            imported = admin('data', 'import', import_request)
            policy = manifest['policy_template']
            policy.update(workspace_id=workspace, version=receipt['policy_version'] + 1,
                          object_id='policy_parcel_import')
            for grant in policy['grants']:
                grant['actor_id'] = receipt['owner_actor_id']
            policy['content_hash'] = content_hash('policy_release', policy)
            admin('policy', 'publish', {'base_policy_version': receipt['policy_version'], 'policy': policy})
            reviewed = admin('catalog', 'inspect', {'draft_id': imported['catalog_draft_id']})
            assert not reviewed['diagnostics']
            approved = admin('catalog', 'confirm', {
                'draft_id': imported['catalog_draft_id'], 'draft_hash': reviewed['draft_hash'],
                'contract_ids': reviewed['draft']['contract_ids'],
                'evidence_ids': sorted({ev['evidence_id'] for contract in reviewed['contracts']
                                        for ev in contract['evidence']}),
                'decision': 'confirm', 'note': 'Reviewed warehouse identifiers, dates and parcel counts.',
            })
            release = admin('catalog', 'publish', {'draft_id': imported['catalog_draft_id'],
                            'confirmation_id': approved['confirmation_id'], 'base_catalog_release_id': None})
            assert release['active']
            assert admin('data', 'import', import_request)['reused']
            base = '/api/v1/workspaces/' + workspace
            with httpx.Client(base_url=url, trust_env=False) as client:
                authenticate(client, SessionCredentials(**json.loads(credentials.read_text())), url)
                catalog = client.get(base + '/catalog/releases/' + release['catalog_release_id'])
                assert catalog.status_code == 200 and 'm_parcels' in catalog.json()['allowed_metric_ids']
                labels = {metric['metric_id']: metric['label'] for metric in catalog.json()['metrics']}
                assert labels['m_parcels'] == '配送件数'
                common = {'workspace_id': workspace, 'provenance': {
                    'origin': 'user', 'producer': 'contractbi', 'parents': []}}
                response = client.post(base + '/requests', headers={'Idempotency-Key': uuid4().hex}, json={
                    **common, 'schema_version': 'openbi/request_submission/v1', 'object_id': 'request_parcel',
                    'mode': 'structured', 'locale': 'en', 'output_mode': 'number', 'payload': {'proposal': {
                        **common, 'schema_version': 'openbi/request_proposal/v1', 'object_id': 'proposal_parcel',
                        'intent': 'query', 'metric_ids': ['m_parcels'], 'dimension_ids': [], 'filters': [],
                        'operator': 'sum', 'display': 'number', 'time': {
                            'field_dimension_id': 'd_delivery_date', 'start': '2026-08-01', 'end': '2026-08-02',
                            'timezone': 'UTC'}}}})
                assert response.status_code == 202, response.text
                job_id = response.json()['object_id']

                def completed():
                    job = client.get(base + '/jobs/' + job_id).json()
                    return job if job['state'] not in ('created', 'running') else None

                job = wait_for(completed, 'parcel CSV result')
                assert job['outcome'] == 'answered', job
                result = client.get(base + '/results/' + job['outputs']['result_ids'][0]).json()
                assert result['rows'] == [[2 + 3 + 5 + 7]]
        finally:
            server.stop()


def test_initialize_live_config_only_records_a_secret_reference(monkeypatch):
    monkeypatch.setenv('OPENBI_MODEL_KEY_PRIMARY', 'fixture-token')
    with native_state() as data:
        cli = DemoProcess(data)
        output = data / 'settings.json'
        options = ('init-config', '--mode', 'live', '--data-dir', str(data),
                   '--output', str(output), '--model', 'synthetic-model', '--base-url')
        for invalid in ('http://example.test/v1', 'https://name@host.test/v1', 'https://host.test/v1?key=a',
                        'https://host.test:99999/v1', 'https://host.test/v1/chat/completions'):
            assert cli.cli(*options, invalid, ok=False)['error']['code'] == 'invalid_contract'
            assert not output.exists()
        example = ROOT / 'config/live.example.json'
        template = load_settings(config=example, environ={})
        assert template.mode == 'live'
        body = CompatibleHTTP.payload(template.model.providers[0], [], template.model.max_output_tokens)
        assert body['max_completion_tokens'] == 2048 and 'max_tokens' not in body
        assert cli.cli(*options, 'https://localhost:4040/v1/')['data'] == {'mode': 'live'}
        raw = output.read_bytes()
        settings = load_settings(config=output, environ={})
        assert settings.mode == 'live'
        assert settings.model.providers[0].secret_ref == 'primary'
        assert settings.model.providers[0].base_url == 'https://localhost:4040/v1'
        assert b'fixture-token' not in raw and stat.S_IMODE(output.stat().st_mode) == 0o600
        assert cli.cli(*options, 'https://another.test/v1', ok=False)['error']['code'] == 'config_conflict'
        assert output.read_bytes() == raw
