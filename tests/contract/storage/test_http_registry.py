"""Actual owner routers against the frozen contract HTTP registration."""
import json
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openbi.domain.contracts import ErrorResponse
from openbi.api.state.session_routes import create_router as sessions
from openbi.api.state.document_routes import create_router as documents

PRODUCT=Path(__file__).resolve().parents[3]

def app_for(state):
    app=FastAPI();app.include_router(sessions(state.sessions,allowed_origins=('http://testserver',)))
    app.include_router(documents(state.sessions,state.auth,state.versions,state.bindings))
    return app

def check_operation(state,identifier):
    registered=json.loads((PRODUCT/'contracts/http/operations.json').read_text())['operations']
    spec=next(v for v in registered if v['operation_id']==identifier)
    actual=app_for(state).openapi()
    owner=[v for v in registered if v['owner']=='storage']
    assert set(actual['paths'])=={v['path'] for v in owner}
    op=actual['paths'][spec['path']][spec['method'].lower()]
    assert op['operationId']==identifier
    assert op['x-openbi-owner']==spec['owner'] and op['x-openbi-privacy']==spec['privacy']
    # FastAPI's final exclude_none encoder omits action:null in extensions.
    # All concrete auth fields must be present and equal; absent action is null.
    assert {key:op['x-openbi-auth'].get(key) for key in spec['auth']}==spec['auth']
    assert set(op['x-openbi-auth'])=={key for key,value in spec['auth'].items() if value is not None}
    expected={str(spec['success_status']):spec['response_type']}
    expected.update({str(s):'ErrorResponse' for s in spec['error_statuses']})
    assert set(op['responses'])==set(expected)
    for status,model in expected.items():
        assert op['responses'][status]['content'][spec['content_type']]['schema']['$ref']==f'#/components/schemas/{model}'
    path_parameters=[v for v in op.get('parameters',[]) if v['in']=='path']
    assert [v['name'] for v in path_parameters]==spec['path_parameters']
    for parameter in path_parameters:
        assert parameter['required'] and parameter['schema']['type']=='string'
        assert parameter['schema']['pattern']==r'^[a-z][a-z0-9_-]{0,63}$'
    assert [v['name'] for v in op.get('parameters',[]) if v['in']=='query']==[v['name'] for v in spec['query_parameters']]
    if spec['request_type']:
        assert op['requestBody']['required']
        assert op['requestBody']['content']['application/json']['schema']['$ref']==f"#/components/schemas/{spec['request_type']}"
    else:assert 'requestBody' not in op
    assert actual['components']['schemas']['ErrorResponse']['additionalProperties'] is False

def test_session_local_registration(state):check_operation(state,'session_local')
def test_session_synthetic_registration(state):check_operation(state,'session_synthetic')
def test_dashboard_read_registration(state):check_operation(state,'dashboard_read')
def test_dashboard_versions_registration(state):check_operation(state,'dashboard_versions')
def test_dashboard_version_registration(state):check_operation(state,'dashboard_version_read')

def test_path_ids_reject_before_authorization(state):
    client=TestClient(app_for(state))
    for path in ['/api/v1/workspaces/Bad/dashboards/dash1','/api/v1/workspaces/w_demo/dashboards/Bad',
                 '/api/v1/workspaces/w_demo/dashboards/dash1/versions/Bad',
                 '/api/v1/workspaces/w_demo/dashboards/'+'a'*65,
                 '/api/v1/workspaces/w_demo/dashboards/dash1/versions/a%0A']:
        reply=client.get(path)
        assert reply.status_code==422 and ErrorResponse.model_validate(reply.json()).error.code=='invalid_contract'
        assert 'Bad' not in reply.text and 'detail' not in reply.json()

def test_error_envelopes_and_storage_refusal(state,monkeypatch):
    client=TestClient(app_for(state));path='/api/v1/workspaces/w_demo/dashboards/missing'
    reply=client.get(path);assert reply.status_code==403
    ErrorResponse.model_validate(reply.json())
    client.cookies.set('openbi_session',state.secrets.get(state.owner_sid).cookie_token)
    reply=client.get(path);assert reply.status_code==404
    ErrorResponse.model_validate(reply.json())
    def unavailable(*args):raise OSError('private_storage_marker')
    monkeypatch.setattr(state.bindings,'read_view',unavailable)
    reply=client.get(path)
    assert reply.status_code==503 and ErrorResponse.model_validate(reply.json()).error.code=='storage_unavailable'
    assert 'private_storage_marker' not in reply.text
    monkeypatch.setattr(state.sessions,'exchange_bootstrap',unavailable)
    reply=client.post('/session/local',headers={'origin':'http://testserver'},json={'bootstrap_token':'a'*32})
    assert reply.status_code==503 and ErrorResponse.model_validate(reply.json()).error.code=='storage_unavailable'

def test_pagination_limits_and_cursor_schema(state):
    app=app_for(state);path='/api/v1/workspaces/{workspace_id}/dashboards/{id}/versions'
    parameters=app.openapi()['paths'][path]['get']['parameters']
    limit=next(p for p in parameters if p['name']=='limit')['schema']
    assert limit['minimum']==1 and limit['maximum']==100
    cursor=next(p for p in parameters if p['name']=='cursor')['schema']
    assert cursor['type']=='string' and cursor['maxLength']==256 and 'anyOf' not in cursor
    assert 'default' not in cursor and 'default' not in limit
    client=TestClient(app)
    for query in [{'limit':0},{'limit':101},{'cursor':'x'*257}]:
        reply=client.get('/api/v1/workspaces/w_demo/dashboards/dash1/versions',params=query)
        assert reply.status_code==422 and ErrorResponse.model_validate(reply.json()).error.code=='invalid_contract'

def test_synthetic_missing_workspace_lookup_status(state):
    client=TestClient(app_for(state));credentials=state.secrets.get(state.owner_sid)
    headers={'origin':'http://testserver','x-csrf-token':credentials.csrf_token}
    client.cookies.set('openbi_session',credentials.cookie_token)
    reply=client.post('/session/synthetic',headers=headers,json={'workspace_id':'missing','actor_id':'reader_a'})
    assert reply.status_code==404 and ErrorResponse.model_validate(reply.json()).error.code=='access_denied'
    assert 'missing' not in reply.text
    client.cookies.clear()
    reply=client.post('/session/synthetic',headers=headers,json={'workspace_id':'missing','actor_id':'reader_a'})
    assert reply.status_code==403 and ErrorResponse.model_validate(reply.json()).error.code=='access_denied'
