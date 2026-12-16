import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from openbi.domain.contracts import DashboardReadView, CursorPage, JobSnapshot, TaskEvent, SessionView, ErrorResponse
from openbi.api.state.session_routes import create_router as session_router
from openbi.api.state.document_routes import create_router as document_router
from openbi.storage.repositories import Jobs


def client_for(state):
    app=FastAPI();app.include_router(session_router(state.sessions,allowed_origins=('http://testserver',)))
    app.include_router(document_router(state.sessions,state.auth,state.versions,state.bindings))
    return TestClient(app)

def test_current_document_projection(state):
    state.graph['evidence1']['sql_template']='SELECT private_mapping_marker FROM physical_table'
    state.create();client=client_for(state)
    client.cookies.set('openbi_session',state.secrets.get(state.owner_sid).cookie_token)
    reply=client.get('/api/v1/workspaces/w_demo/dashboards/dash1')
    assert reply.status_code==200
    view=DashboardReadView.model_validate(reply.json())
    assert view.binding_revision==1 and view.results[0].rows==[['72.00']]
    assert view.evidence[0].sql_template is None and 'private_mapping_marker' not in reply.text
    assert 'access_context' not in reply.text and 'token_hash' not in reply.text and 'sql_template": "SELECT' not in reply.text

def test_historical_document_projection(state):
    state.create();client=client_for(state)
    client.cookies.set('openbi_session',state.secrets.get(state.owner_sid).cookie_token)
    reply=client.get('/api/v1/workspaces/w_demo/dashboards/dash1/versions/ver1')
    assert reply.status_code==200 and DashboardReadView.model_validate(reply.json()).version.object_id=='ver1'

def test_versions_cursor_contract(state):
    state.create();client=client_for(state);client.cookies.set('openbi_session',state.secrets.get(state.owner_sid).cookie_token)
    reply=client.get('/api/v1/workspaces/w_demo/dashboards/dash1/versions')
    assert reply.status_code==200 and CursorPage.model_validate(reply.json()).items[0].version_id=='ver1'

def test_job_event_contract(state):
    state.create()
    with state.db.transaction(write=False) as c:
        job=Jobs(state.db,c).get('w_demo','job1');events=Jobs(state.db,c).events('w_demo','job1')
    assert JobSnapshot.model_validate_json(job.model_dump_json()).state=='completed'
    assert [TaskEvent.model_validate_json(e.model_dump_json()).seq for e in events]==[1,2]
    assert events[-1].state==job.state and events[-1].seq==job.last_seq

def test_local_session_projection_and_one_time_cookie(state):
    client=client_for(state);token=state.sessions.provision_bootstrap()
    reply=client.post('/session/local',headers={'origin':'http://testserver'},json={'bootstrap_token':token})
    assert reply.status_code==200; view=SessionView.model_validate(reply.json())
    assert view.actor_id=='owner1' and token not in reply.text
    assert 'httponly' in reply.headers['set-cookie'].lower() and 'samesite=strict' in reply.headers['set-cookie'].lower()
    replay=client.post('/session/local',headers={'origin':'http://testserver'},json={'bootstrap_token':token})
    assert replay.status_code==403

def test_session_csrf_origin_and_safe_validation(state):
    client=client_for(state);credential=state.secrets.get(state.owner_sid)
    client.cookies.set('openbi_session',credential.cookie_token)
    body={'workspace_id':'w_demo','actor_id':'reader_a'}
    assert client.post('/session/synthetic',json=body,headers={'origin':'http://testserver'}).status_code==403
    assert client.post('/session/synthetic',json=body,headers={'origin':'http://evil.example','x-csrf-token':credential.csrf_token}).status_code==403
    bad=client.post('/session/synthetic',json={**body,'role':'admin'},headers={'origin':'http://testserver','x-csrf-token':credential.csrf_token})
    assert bad.status_code==422 and ErrorResponse.model_validate(bad.json()).error.code=='invalid_contract'
    valid=client.post('/session/synthetic',json=body,headers={'origin':'http://testserver','x-csrf-token':credential.csrf_token})
    assert valid.status_code==200 and SessionView.model_validate(valid.json()).actor_id=='reader_a'
