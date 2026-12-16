"""Five real HTTP transports over real storage state, without application's app."""
import json
import pytest
from sqlalchemy import select
from http_state import HTTPState, BASE, PRODUCT
from openbi.storage import models as m
from openbi.storage import Database, IngestionRepository, Artifacts
from openbi.domain.contracts import (ErrorResponse, ConnectionReceipt, ConnectionSpec, ImportReceipt,
    SourceSnapshot, CatalogRelease, AuthorizedCatalog, PhysicalColumn)
from openbi.domain.hashing import bytes_hash, content_hash
from openbi.domain.semantics import validate_domain
from openbi.catalog.metrics import catalog_configuration

OPERATIONS = ['catalog_read','connection_create','source_snapshot_read','data_import','catalog_publish']


@pytest.fixture
def state(tmp_path):
    value = HTTPState(tmp_path)
    yield value
    value.close()


def endpoint(state, operation, *, ready=False):
    if operation == 'connection_create':
        return 'POST',BASE+'/connections',state.connection().model_dump(mode='json')
    if operation == 'data_import':
        return 'POST',BASE+'/imports',{'resource_ref':'res_data','manifest_ref':'res_manifest'}
    if operation == 'catalog_publish':
        return 'POST',BASE+'/catalog/releases',state.approved() if ready else {
            'draft_id':'missing','confirmation_id':'missing','base_catalog_release_id':None}
    if operation == 'source_snapshot_read':
        if ready:
            receipt = state.imported()
            source = state.repository().snapshot('w_demo',receipt['source_snapshot_id'])
            return 'GET',BASE+f'/sources/{source.connection_id}/snapshots/{source.object_id}',None
        return 'GET',BASE+'/sources/missing/snapshots/missing',None
    if ready:
        return 'GET',BASE+'/catalog/releases/'+state.published()['object_id'],None
    return 'GET',BASE+'/catalog/releases/missing',None


def request(client, method, path, body):
    return client.request(method,path,json=body) if body is not None else client.request(method,path)


@pytest.mark.parametrize('operation', OPERATIONS)
@pytest.mark.parametrize('outcome', ['success','forbidden','missing','invalid','unavailable'])
def test_http_statuses(operation, outcome, state):
    method,path,body = endpoint(state,operation,ready=outcome == 'success')
    if outcome == 'forbidden':
        state.client.cookies.clear()
    elif outcome == 'missing':
        if operation == 'connection_create': body['location_ref'] = 'missing'
        if operation == 'data_import': body['resource_ref'] = 'missing'
    elif outcome == 'invalid':
        path = path.replace('w_demo','BadPrivateInput')
    elif outcome == 'unavailable':
        def fault(stage):
            if stage == 'before_commit': raise OSError('private driver details')
        state.db.fault = fault
    response = request(state.client,method,path,body)
    expected = {'success':200 if method == 'GET' else 201,'forbidden':403,'missing':404,'invalid':422,'unavailable':503}[outcome]
    assert response.status_code == expected, response.text
    if outcome != 'success':
        ErrorResponse.model_validate(response.json())
        assert 'BadPrivateInput' not in response.text and 'private driver details' not in response.text
    else:
        expected_type = {'catalog_read':AuthorizedCatalog,'connection_create':ConnectionReceipt,
            'source_snapshot_read':SourceSnapshot,'data_import':ImportReceipt,'catalog_publish':CatalogRelease}[operation]
        expected_type.model_validate(response.json())
        assert response.headers['cache-control'] == 'no-store'
        assert str(state.root) not in response.text
        if operation == 'connection_create':
            receipt = response.json()
            assert receipt == {'connection_id':'conn_http','location_ref':'res_data','source_snapshot_id':None,'read_only':True}
            assert state.artifact('connection_spec','conn_http',ConnectionSpec) == state.connection()


@pytest.mark.parametrize('operation', ['connection_create','data_import','catalog_publish'])
def test_http_conflict(operation, state):
    if operation == 'connection_create':
        method,path,body = endpoint(state,operation)
        assert request(state.client,method,path,body).status_code == 201
        body['scope'][0]['column_ids'].remove('f_meter')
    elif operation == 'catalog_publish':
        state.published()
        method,path,body = 'POST',BASE+'/catalog/releases',{
            'draft_id':state.draft.draft_id,'confirmation_id':state.approval.confirmation_id,'base_catalog_release_id':None}
    else:
        state.imported()
        configuration = json.loads((state.package/'semantic/catalog.json').read_text())
        configuration['metrics'][0]['label'] = 'Another explicit label'
        configuration['content_hash'] = content_hash('catalog_release',configuration)
        path2 = state.package/'semantic/renamed.json'; path2.write_text(json.dumps(configuration))
        state.register('res_configuration2',path2,'manifest')
        state.configuration_refs[('w_demo','res_manifest')] = 'res_configuration2'
        state.client.close(); state.mount()
        method,path,body = endpoint(state,operation)
    response = request(state.client,method,path,body)
    assert response.status_code == 409, response.text
    assert ErrorResponse.model_validate(response.json()).error.code in {'version_conflict','idempotency_conflict'}


@pytest.mark.parametrize('operation', ['connection_create','data_import','catalog_publish'])
@pytest.mark.parametrize('barrier', ['csrf','origin','host'])
def test_http_management_barriers(operation, barrier, state):
    method,path,body = endpoint(state,operation)
    if barrier == 'csrf': state.client.headers.pop('x-csrf-token')
    elif barrier == 'origin': state.client.headers['origin'] = 'http://foreign.invalid'
    else: state.client.headers['host'] = 'foreign.invalid'
    response = request(state.client,method,path,body)
    assert response.status_code == 403, response.text
    assert ErrorResponse.model_validate(response.json()).error.code == 'access_denied'


@pytest.mark.parametrize('slug', ['restart_definition','authorized_names','source_scope','registered_only','configuration_hash'])
def test_http_real_chain(slug, state):
    if slug == 'registered_only':
        body = state.connection().model_dump(mode='json')
        body['location_ref'] = '/arbitrary/resource'
        assert state.client.post(BASE+'/connections',json=body).status_code == 422
        body = state.connection().model_dump(mode='json');body['kind'] = 'duckdb'
        assert state.client.post(BASE+'/connections',json=body).status_code == 422
        body = state.connection().model_dump(mode='json');body['secret_ref'] = 'secret_test'
        assert state.client.post(BASE+'/connections',json=body).status_code == 422
        reader = state.client_for(state.reader_sid)
        assert reader.post(BASE+'/connections',json=state.connection().model_dump(mode='json')).status_code == 403
        reader.close()
        return
    if slug == 'configuration_hash':
        # File modification cannot escape the registered hash/identity check.
        path = state.package/'semantic/catalog.json'
        path.write_bytes(path.read_bytes()+b' ')
        response = state.client.post(BASE+'/imports',json={'resource_ref':'res_data','manifest_ref':'res_manifest'})
        assert response.status_code == 409
        with state.db.transaction(write=False) as c:
            assert c.execute(select(m.source_snapshots)).all() == []
        return
    release = state.published()
    assert {r['metric_id']:r['label'] for r in release['metrics']} == {
        'm_used':'用电量','m_meter_end':'期末读数','m_rows':'记录数'}
    repo = state.repository()
    confirmed = repo.contracts('w_demo',release['contract_ids'])
    assert set(release['contract_ids']).isdisjoint(state.draft.contract_ids)
    assert all(c.confirmation == 'confirmed' for c in confirmed)
    validate_domain('CatalogRelease',release,{c.object_id:c.model_dump(mode='json') for c in confirmed})
    if slug == 'restart_definition':
        definition = catalog_configuration(state.draft,repo.contracts('w_demo',state.draft.contract_ids),repo,'w_demo')
        path = repo.analysis_path('w_demo',release['source_snapshot_id'])
        database_hash = bytes_hash(path.read_bytes())
        state.db.close();state.open_database();state.client.close();state.mount()
        repo = state.repository()
        assert catalog_configuration(state.draft,repo.contracts('w_demo',state.draft.contract_ids),repo,'w_demo') == definition
        assert bytes_hash(repo.analysis_path('w_demo',release['source_snapshot_id']).read_bytes()) == database_hash
        result = state.client.get(BASE+'/catalog/releases/'+release['object_id'])
        assert result.status_code == 200, result.text
        assert state.imported()['reused'] is True
    elif slug == 'authorized_names':
        reader = state.client_for(state.reader_sid)
        response = reader.get(BASE+'/catalog/releases/'+release['object_id'])
        assert response.status_code == 200, response.text
        projection = AuthorizedCatalog.model_validate(response.json())
        assert [m.metric_id for m in projection.metrics] == ['m_used']
        assert projection.allowed_column_ids == ['f_day','f_site','f_used']
        assert '期末读数' not in response.text and 'f_meter' not in response.text and 'm_rows' not in response.text
        source = repo.snapshot('w_demo',release['source_snapshot_id'])
        path = BASE+f'/sources/{source.connection_id}/snapshots/{source.object_id}'
        assert reader.get(path).status_code == 403
        state.sessions.revoke(state.reader_sid)
        assert reader.get(BASE+'/catalog/releases/'+release['object_id']).status_code == 403
        reader.close()
    else:
        source = repo.snapshot('w_demo',release['source_snapshot_id'])
        path = BASE+f'/sources/{source.connection_id}/snapshots/{source.object_id}'
        assert state.client.get(path.replace(source.connection_id,'wrong_source')).status_code == 404
        # Construct an independent approved projection input in real storage;
        # an extra physical column must not appear in the HTTP response.
        table = source.tables[0]
        extended = table.model_copy(update={'columns':[*table.columns,PhysicalColumn(
            column_id='hidden_physical',physical_name='hidden_physical',logical_type='string',nullable=True)]})
        extra = source.model_copy(update={'object_id':'snap_extra','tables':[extended,*source.tables[1:]],
            'content_hash':bytes_hash(b'independent hidden projection input')})
        with state.db.transaction() as c:
            a = Artifacts(state.db,c)
            a.put(extra,a.acl('w_demo','source_snapshot',source.object_id))
        response = state.client.get(BASE+f'/sources/{source.connection_id}/snapshots/snap_extra')
        assert response.status_code == 200, response.text
        assert 'hidden_physical' not in response.text


def test_independent_energy_answers_match():
    oracle = json.loads((PRODUCT/'tests/fixtures/onboarding/oracle.json').read_text())
    independent = json.loads((PRODUCT/'tests/oracles/energy-tiny.json').read_text())
    assert oracle == independent
