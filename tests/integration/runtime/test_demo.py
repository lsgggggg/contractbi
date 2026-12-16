"""Showcase requests exercise the real session, ingestion, and authorization services."""
import os
import signal
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from openbi.api.app import create_app
from openbi.application.demo import SHOWCASE
from openbi.catalog.release import CatalogService
from openbi.config.settings import RuntimeSettings
from openbi.domain.contracts import SessionCreateInput
from openbi.runtime.processes import identity
from openbi.runtime.web_assets import mount_static
from openbi.storage.errors import StateError
from scripts.verify_demo import Showcase
from tests.support.runtime.showcase import DemoProcess, native_state

ORIGIN = 'http://127.0.0.1:18080'
BASE = f'/api/v1/workspaces/{SHOWCASE}'
BOOTSTRAP = '/api/v1/demo/bootstrap'
SESSION = '/api/v1/demo/session'
HEADERS = {'Origin': ORIGIN}


def app_for(path, **kwargs):
    return create_app(settings=RuntimeSettings.defaults(path, [str(path)]), **kwargs)


@pytest.fixture(scope='module')
def demo():
    with native_state() as data:
        app = app_for(data, demo_mode=True)
        with TestClient(app, base_url=ORIGIN) as client:
            yield app, client
        assert not (data / 'secrets/bootstrap.json').exists()
        assert not (data / 'secrets/bootstrap-reference.json').exists()


def issue(client, actor, headers=None):
    return client.post(SESSION, json={'actor_id': actor}, headers=HEADERS if headers is None else headers)


def test_normal_app_has_no_showcase_routes(tmp_path):
    (tmp_path / 'index.html').write_text('<title>ContractBI</title>')
    with native_state() as data:
        app = app_for(data, demo_mode=False)
        mount_static(app, tmp_path)
        with TestClient(app, base_url=ORIGIN) as client:
            assert client.get(BOOTSTRAP, headers=HEADERS).status_code == 404
            assert issue(client, 'demo_editor').status_code == 404
            with sqlite3.connect(data / 'state.sqlite3') as db:
                assert db.execute('SELECT workspace_id FROM workspaces').fetchall() == [('w_demo',)]
        assert (data / 'secrets/bootstrap.json').is_file()


def test_demo_bootstrap_and_session_validate_exact_origin_and_host(demo):
    app, client = demo
    for headers in (
        {'Origin': 'http://localhost:18080'},
        {'Origin': ORIGIN + '/'},
        {**HEADERS, 'Host': 'localhost:18080'},
        {'Referer': ORIGIN + '/', 'Sec-Fetch-Site': 'same-site'},
        {'Referer': 'http://localhost:18080/', 'Sec-Fetch-Site': 'same-origin'},
        {},
    ):
        for reply in (client.get(BOOTSTRAP, headers=headers), issue(client, 'demo_editor', headers)):
            assert reply.status_code == 403
            assert reply.headers['Cache-Control'] == 'no-store'
    same_origin_get = {'Referer': ORIGIN + '/', 'Sec-Fetch-Site': 'same-origin'}
    assert client.get(BOOTSTRAP, headers=same_origin_get).status_code == 200
    assert issue(client, 'demo_editor', same_origin_get).status_code == 403
    reply = client.get(BOOTSTRAP, headers=HEADERS)
    assert reply.status_code == 200 and reply.headers['Cache-Control'] == 'no-store'
    body = reply.json()
    assert body['default_actor_id'] == 'demo_editor' and body['mode'] == 'offline'
    assert [p['actor_id'] for p in body['personas']] == ['demo_editor', 'demo_analyst']
    assert all(p['mode'] == 'offline_scenario' for p in body['presets'])
    assert not {'csrf_token', 'bootstrap_token', 'owner1'} & set(reply.text.replace('"', ' ').split())
    for actor in ('owner1', 'reader_a', '', None, ['demo_editor']):
        denied = issue(client, actor)
        assert denied.status_code in (403, 422)
        assert denied.headers['Cache-Control'] == 'no-store'
        assert 'Set-Cookie' not in denied.headers
    assert client.post('/session/local', json={'bootstrap_token': 'x' * 43}, headers=HEADERS).status_code == 403
    assert set(app.openapi()['paths']).isdisjoint((BOOTSTRAP, SESSION))
    conflicting = app.state.installation.settings.model_copy(update={'mode': 'live'})
    with pytest.raises(StateError, match='config_conflict'):
        create_app(settings=conflicting, demo_mode=True)


def test_demo_switch_revokes_only_previous_showcase_cookie(demo):
    app, client = demo
    installation = app.state.installation
    sessions = installation.sessions
    ref = sessions.create_session(SessionCreateInput(workspace_id=None, identity_mode='local_owner'),
                                  installation.identity.actor_id).value.session_file_ref
    owner = installation.secrets.get(ref)
    client.cookies.clear()
    client.cookies.set('openbi_session', owner.cookie_token)
    catalog_id = client.get(BOOTSTRAP, headers=HEADERS).json()['catalog_release_id']
    url = BASE + '/catalog/releases/' + catalog_id
    current = owner.cookie_token
    for actor, metrics in [('demo_editor', {'m_used', 'm_meter_end', 'm_rows'}),
                           ('demo_analyst', {'m_used'}), ('demo_editor', {'m_used', 'm_meter_end', 'm_rows'}),
                           ('demo_analyst', {'m_used'})]:
        reply = issue(client, actor)
        assert reply.status_code == 200
        cookie = reply.headers['Set-Cookie']
        assert 'HttpOnly' in cookie and 'SameSite=strict' in cookie and 'Cache-Control' in reply.headers
        session = reply.json()
        assert session['actor_id'] == actor and session['identity_mode'] == 'synthetic_demo'
        assert 'session_id' not in session and 'bootstrap_token' not in session
        next_cookie = reply.cookies['openbi_session']
        if current == owner.cookie_token:
            assert sessions.authenticate(current) == owner.session_id
        else:
            previous = TestClient(app, base_url=ORIGIN, cookies={'openbi_session': current})
            try:
                assert previous.get(url).status_code == 403
            finally:
                previous.close()
        client.cookies.clear()
        client.cookies.set('openbi_session', next_cookie)
        projection = client.get(url).json()
        assert set(projection['allowed_metric_ids']) == metrics
        if actor == 'demo_analyst':
            assert 'd_meter_site' not in projection['allowed_dimension_ids']
            assert all(d['entity_domain'] is None for d in projection['dimensions'])
        current = next_cookie
    assert sessions.authenticate(owner.cookie_token) == owner.session_id


@pytest.mark.parametrize('actor', ['demo_editor', 'demo_analyst'])
def test_demo_personas_cannot_access_any_local_owner_http_route(demo, actor):
    app, client = demo
    client.cookies.clear()
    csrf = issue(client, actor).json()['csrf_token']
    headers = {**HEADERS, 'X-CSRF-Token': csrf}
    fixtures = {
        'connection_create': {'schema_version': 'openbi/connection_spec/v1', 'object_id': 'connection1',
            'workspace_id': SHOWCASE, 'provenance': {'origin': 'user', 'producer': 'contractbi', 'parents': []},
            'kind': 'csv_import', 'location_ref': 'res_data', 'scope': [{'table_id': 't_energy', 'column_ids': ['f_site']}],
            'read_only': True, 'sample_limit': 0, 'egress': 'none'},
        'data_import': {'resource_ref': 'res_data', 'manifest_ref': 'res_manifest'},
        'catalog_publish': {'draft_id': 'draft1', 'confirmation_id': 'confirmation1', 'base_catalog_release_id': None},
        'source_snapshot_read': None,
    }
    operations = {}
    for path, methods in app.openapi()['paths'].items():
        for method, route in methods.items():
            if route.get('x-openbi-auth', {}).get('mode') == 'session_local_admin':
                operations[route['operationId']] = (method, path)
    assert operations.keys() == fixtures.keys()
    for operation, (method, path) in operations.items():
        response = client.request(method.upper(), path.format(workspace_id=SHOWCASE, id='source1',
            snapshot_id='snapshot1'), json=fixtures[operation], headers=headers)
        assert response.status_code == 403, (operation, response.text)
    legacy = client.post('/session/synthetic', headers=headers,
                         json={'workspace_id': SHOWCASE, 'actor_id': 'demo_editor'})
    assert legacy.status_code == 403


def test_demo_recovers_after_confirmation_commit(monkeypatch):
    with native_state() as data:
        app = app_for(data, demo_mode=True)
        with monkeypatch.context() as patch:
            def interrupted(*args):
                raise StateError('interrupted')
            patch.setattr(CatalogService, 'publish_catalog_request', interrupted)
            with pytest.raises(StateError, match='interrupted'):
                with TestClient(app, base_url=ORIGIN):
                    pass
        with sqlite3.connect(data / 'state.sqlite3') as db:
            assert db.execute('SELECT policy_version,active_catalog_id FROM workspaces').fetchall() == [(2, None)]
            previous = db.execute("SELECT artifact_id FROM artifacts WHERE kind='confirmation_record'").fetchall()
            assert len(previous) == 1
        # A leftover private staging file is harmless; the canonical input
        # passed the hash checks again before the catalog was published.
        (data / 'inputs/energy-showcase/.input-interrupted').write_bytes(b'incomplete staging bytes')
        with TestClient(app_for(data, demo_mode=True), base_url=ORIGIN) as client:
            assert client.get(BOOTSTRAP, headers=HEADERS).status_code == 200
            with sqlite3.connect(data / 'state.sqlite3') as db:
                assert db.execute('SELECT policy_version,active_catalog_id FROM workspaces').fetchone()[0] == 2
                assert db.execute("SELECT artifact_id FROM artifacts WHERE kind='confirmation_record'").fetchall() == previous
        source = data / 'inputs/energy-showcase/data-spec/station_day.csv'
        source.write_bytes(source.read_bytes() + b'\n')
        with pytest.raises(StateError, match='stale_source'):
            with TestClient(app_for(data, demo_mode=True), base_url=ORIGIN):
                pass


def test_demo_detached_restart_preserves_dashboard_and_recovers_stale_socket():
    with native_state() as data:
        service = DemoProcess(data)
        try:
            url = service.start()
            demo = Showcase(url)
            demo.switch('demo_editor')
            job = demo.query()
            dashboard = job['outputs']['document_id']
            original = demo.dashboard(dashboard)
            catalog_id = demo.metadata['catalog_release_id']
            service.stop()
            assert not (data / 'admin.sock').exists()
            assert service.start() == url
            restarted = Showcase(url)
            restarted.switch('demo_editor')
            assert restarted.metadata['catalog_release_id'] == catalog_id
            assert restarted.dashboard(dashboard) == original
            pid = service.pid
            os.killpg(pid, signal.SIGKILL)
            deadline = time.monotonic() + 10
            while identity(pid) is not None and time.monotonic() < deadline:
                time.sleep(0.05)
            assert identity(pid) is None and (data / 'admin.sock').is_socket()
            service.pid = None
            assert service.start() == url
            recovered = Showcase(url)
            recovered.switch('demo_editor')
            assert recovered.dashboard(dashboard) == original
        finally:
            service.stop()


def test_demo_cli_refuses_insecure_and_production_data_dirs():
    with native_state() as data:
        service = DemoProcess(data)
        public = data / 'public'
        public.mkdir(mode=0o755)
        alias = data / 'alias'
        alias.symlink_to(public, target_is_directory=True)
        for unsafe in (public, alias):
            error = service.cli('demo', '--data-dir', str(unsafe), '--no-browser', ok=False)
            assert error['error']['code'] == 'unsafe_data_dir'
        with TestClient(app_for(data), base_url=ORIGIN):
            pass
        error = service.cli('demo', '--data-dir', str(data), '--no-browser', ok=False)
        assert error['error']['code'] == 'config_conflict'


def test_previous_demo_directory_has_explicit_upgrade_message():
    with native_state() as data:
        (data / 'demo-runtime.lock').touch(mode=0o600)
        (data / 'state.sqlite3').write_bytes(b'legacy demo')
        cli = DemoProcess(data)
        result = cli.cli('demo', '--data-dir', str(data), '--no-browser', ok=False)
        assert result['error']['code'] == 'config_conflict'
        assert (data / 'state.sqlite3').read_bytes() == b'legacy demo'
        assert not (data / 'demo-energy-showcase-v1.lock').exists()


def test_showcase_answers_match_independent_decimal_oracle(demo):
    from uuid import uuid4
    import json

    from tests.support.runtime.showcase import ROOT
    oracle = json.loads((ROOT / 'tests/oracles/energy-showcase.json').read_text())
    _, client = demo

    def query(mode, payload):
        headers = {**HEADERS, 'X-CSRF-Token': csrf, 'Idempotency-Key': uuid4().hex}
        submitted = client.post(BASE + '/requests', headers=headers, json={
            'schema_version': 'openbi/request_submission/v1', 'object_id': 'request_' + uuid4().hex,
            'workspace_id': SHOWCASE, 'provenance': {'origin': 'user', 'producer': 'contractbi', 'parents': []},
            'locale': 'en', 'output_mode': 'dashboard', 'mode': mode, 'payload': payload})
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()['object_id']
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            job = client.get(BASE + '/jobs/' + job_id, headers=HEADERS).json()
            if job['state'] not in ('created', 'running'):
                break
            time.sleep(.05)
        assert job['outcome'] == 'answered', job
        view = client.get(BASE + '/dashboards/' + job['outputs']['document_id'], headers=HEADERS).json()
        assert view['evidence'][0]['sql_template'] is None
        return view['results'][0], view['version']['document_snapshot']['widgets'][0]['type']

    displays = {'showcase_stations': 'bar', 'showcase_trend': 'line', 'showcase_closing': 'bar', 'showcase_total': 'number'}
    for role in ('demo_analyst', 'demo_editor'):
        client.cookies.clear()
        csrf = issue(client, role).json()['csrf_token']
        for scenario, expected in oracle[role].items():
            result, display = query('offline_scenario', {'scenario_id': scenario})
            assert (result['rows'], display) == (expected, displays[scenario])
            quality = result['completeness']
            if scenario == 'showcase_closing':
                assert (quality['status'], quality['missing_cells'], quality['expected_entities'],
                        quality['observed_entities']) == ('incomplete', 1, 6, 5)
            elif scenario == 'showcase_trend' and role == 'demo_editor':
                assert (quality['status'], quality['missing_cells']) == ('incomplete', 1)
            else:
                assert (quality['status'], quality['missing_cells']) == ('complete', 0)
    result, _ = query('structured', {'proposal': {
        'schema_version': 'openbi/request_proposal/v1', 'object_id': 'prop_showcase_count',
        'workspace_id': SHOWCASE, 'provenance': {'origin': 'user', 'producer': 'contractbi', 'parents': []},
        'intent': 'query', 'metric_ids': ['m_rows'], 'dimension_ids': [], 'filters': [],
        'time': {'field_dimension_id': 'd_day', 'start': '2026-09-01', 'end': '2026-09-30',
                 'timezone': 'Asia/Shanghai'}, 'operator': 'count', 'display': 'number',
    }})
    assert result['rows'] == [[oracle['usage_rows']]]


def query_scenario(client, csrf, scenario, *, outcome='answered'):
    from uuid import uuid4
    response = client.post(BASE + '/requests', headers={**HEADERS, 'X-CSRF-Token': csrf,
        'Idempotency-Key': uuid4().hex}, json={
        'schema_version': 'openbi/request_submission/v1', 'object_id': 'request_' + uuid4().hex,
        'workspace_id': SHOWCASE, 'provenance': {'origin': 'user', 'producer': 'contractbi', 'parents': []},
        'locale': 'en', 'output_mode': 'dashboard', 'mode': 'offline_scenario',
        'payload': {'scenario_id': scenario}})
    assert response.status_code == 202, response.text
    job = response.json()
    deadline = time.monotonic() + 45
    while job['state'] in ('created', 'running') and time.monotonic() < deadline:
        time.sleep(.05)
        response = client.get(BASE + '/jobs/' + job['object_id'], headers=HEADERS)
        assert response.status_code == 200, response.text
        job = response.json()
    assert job['outcome'] == outcome, job
    if outcome == 'denied':
        assert job['outputs']['result_ids'] == [] and job['outputs']['document_id'] is None
        return job
    response = client.get(BASE + '/dashboards/' + job['outputs']['document_id'], headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def test_demo_default_board_is_declarative_and_keeps_original_preset_order(demo):
    _, client = demo
    metadata = client.get(BOOTSTRAP, headers=HEADERS).json()
    assert set(metadata) == {'enabled', 'mode', 'workspace_id', 'catalog_release_id',
                             'default_actor_id', 'personas', 'presets', 'default_board'}
    assert [p['scenario_id'] for p in metadata['presets']] == [
        'showcase_stations', 'showcase_trend', 'showcase_closing', 'showcase_total',
        'showcase_matrix', 'showcase_records']
    board = metadata['default_board']
    assert len(board) == len({card['card_id'] for card in board}) == 7
    assert [card['span'] for card in board] == [{'w': w} for w in [4, 4, 4, 6, 6, 7, 5]]
    assert [card['default_variant'] for card in board] == ['kpi', 'kpi', 'coverage_kpi', 'bar', 'area', 'heatmap', 'hbar']
    assert board[2]['scenario_id'] == board[6]['scenario_id'] == 'showcase_closing'
    presets = {p['scenario_id']: p for p in metadata['presets']}
    for card in board:
        assert set(card) == {'card_id', 'scenario_id', 'metric_id', 'span', 'default_variant', 'title', 'subtitle'}
        assert card['metric_id'] == presets[card['scenario_id']]['metric_id']
        assert set(card['title']) == set(card['subtitle']) == {'zh-CN', 'en'}
    assert board[1]['title'] == {'zh-CN': '站点-日期总记录数', 'en': 'Station-day records'}


def test_demo_matrix_and_records_use_governed_queries(demo):
    _, client = demo
    client.cookies.clear()
    csrf = issue(client, 'demo_editor').json()['csrf_token']
    view = query_scenario(client, csrf, 'showcase_matrix')
    result = view['results'][0]
    assert result['row_count'] == len(result['rows']) == 180
    assert ['East-D', '2026-09-15', None] in result['rows']
    assert (result['completeness']['status'], result['completeness']['missing_cells']) == ('incomplete', 1)
    assert view['version']['document_snapshot']['widgets'][0]['type'] == 'table'
    assert 'sum_confirmed_flow' in view['evidence'][0]['explanation_codes']
    counted = query_scenario(client, csrf, 'showcase_records')
    assert counted['results'][0]['rows'] == [[180]]
    assert counted['version']['document_snapshot']['widgets'][0]['type'] == 'number'
    assert 'count_rows' in counted['evidence'][0]['explanation_codes']
    client.cookies.clear()
    csrf = issue(client, 'demo_analyst').json()['csrf_token']
    query_scenario(client, csrf, 'showcase_records', outcome='denied')
    query_scenario(client, csrf, 'showcase_closing', outcome='denied')
    restricted = query_scenario(client, csrf, 'showcase_matrix')['results'][0]
    assert restricted['row_count'] == 60
    assert {row[0] for row in restricted['rows']} == {'North-A', 'North-B'}
    assert restricted['completeness']['status'] == 'complete'


def test_initialized_v010_demo_directory_can_read_history_and_run_new_presets(monkeypatch):
    import hashlib
    from openbi.application import assembly
    # Simulate the original registry: only the four byte-stable sample scenarios.
    # The original installer/policy/storage format is intentionally unchanged.
    with native_state() as data:
        with monkeypatch.context() as old:
            old.setattr(assembly, 'showcase_proposals', lambda: {})
            with TestClient(app_for(data, demo_mode=True), base_url=ORIGIN) as client:
                csrf = issue(client, 'demo_editor').json()['csrf_token']
                original = query_scenario(client, csrf, 'showcase_total')
                catalog = client.get(BOOTSTRAP, headers=HEADERS).json()['catalog_release_id']
        inputs = data / 'inputs/energy-showcase'
        before = {str(p.relative_to(inputs)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in inputs.rglob('*') if p.is_file()}
        with TestClient(app_for(data, demo_mode=True), base_url=ORIGIN) as client:
            csrf = issue(client, 'demo_editor').json()['csrf_token']
            assert client.get(BOOTSTRAP, headers=HEADERS).json()['catalog_release_id'] == catalog
            dashboard = original['version']['dashboard_id']
            restored = client.get(BASE + '/dashboards/' + dashboard, headers=HEADERS)
            assert restored.status_code == 200, restored.text
            assert restored.json()['version'] == original['version']
            assert restored.json()['results'][0]['rows'] == [['107707.42']]
            assert query_scenario(client, csrf, 'showcase_records')['results'][0]['rows'] == [[180]]
            assert query_scenario(client, csrf, 'showcase_matrix')['results'][0]['row_count'] == 180
        after = {str(p.relative_to(inputs)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in inputs.rglob('*') if p.is_file()}
        assert after == before
