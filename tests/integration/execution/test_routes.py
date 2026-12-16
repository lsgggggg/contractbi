"""Frozen HTTP registry comparisons and current-authorization reads, without app mocks."""
import hashlib
import json
import os
from pathlib import Path
import pytest
from pydantic import TypeAdapter
from openbi.api.state.session_routes import COOKIE_NAME
from openbi.domain.contracts import (
    ID, ErrorResponse, FactSet, PolicyPublishInput, PolicyRelease, QueryEvidence,
    RequestProposal, ResultEnvelope, WorkspaceCreateInput,
)
from openbi.domain.hashing import content_hash
from openbi.workspace import WorkspaceService
from tests.support.execution.fixtures import Fixture, PRODUCT
from tests.support.execution.driver_spy import analysis_calls, read_log
from tests.support.execution.route_fixture import client_for, publish

REGISTRY_PATH = PRODUCT / 'contracts/http/operations.json'
REGISTRY = json.loads(REGISTRY_PATH.read_text())
OPERATIONS = {row['operation_id']: row for row in REGISTRY['operations'] if row['owner'] == 'execution'}
MODELS = {'result_read': ResultEnvelope, 'facts_read': FactSet, 'query_evidence_read': QueryEvidence}
ROUTE_VARIANTS = (
    "metadata", "success", "cross_workspace", "not_found", "fingerprint",
    "invalid_id", "session_denied", "storage_unavailable",
)
ORACLE_PATH = PRODUCT / 'tests/fixtures/onboarding/oracle.json'


def nullable_equal(actual, registered):
    if isinstance(registered, dict):
        assert isinstance(actual, dict)
        assert not set(actual) - set(registered)
        for key, value in registered.items():
            if key not in actual:
                assert value is None, key
            else:
                nullable_equal(actual[key], value)
    else:
        assert actual == registered


def check_metadata(app, registered):
    document = app.openapi()
    assert set(document['paths']) == {row['path'] for row in OPERATIONS.values()}
    path = document['paths'][registered['path']]
    assert set(path) == {registered['method'].lower()}
    operation = path['get']
    assert operation['operationId'] == registered['operation_id']
    parameters = operation.get('parameters', [])
    assert [p['name'] for p in parameters if p['in'] == 'path'] == registered['path_parameters']
    assert [p['name'] for p in parameters if p['in'] == 'query'] == registered['query_parameters']
    assert len(parameters) == 2
    frozen_id = TypeAdapter(ID).json_schema()
    for parameter in parameters:
        assert parameter['required'] is True
        assert {k: v for k, v in parameter['schema'].items() if k != 'title'} == frozen_id
    assert registered['request_type'] is None and 'requestBody' not in operation
    responses = operation['responses']
    assert set(responses) == {str(s) for s in [registered['success_status'], *registered['error_statuses']]}
    for status, response in responses.items():
        assert set(response['content']) == {registered['content_type']}
        expected = registered['response_type'] if int(status) == registered['success_status'] else 'ErrorResponse'
        assert response['content'][registered['content_type']]['schema'] == {'$ref': '#/components/schemas/' + expected}
        assert document['components']['schemas'][expected]['additionalProperties'] is False
    for key in ('owner', 'auth', 'idempotency', 'privacy'):
        nullable_equal(operation.get('x-openbi-' + key), registered[key])
    assert set(registered) == {'operation_id', 'method', 'path', 'owner', 'path_parameters',
        'query_parameters', 'request_type', 'response_type', 'success_status', 'error_statuses',
        'content_type', 'auth', 'idempotency', 'privacy'}
    return operation


@pytest.mark.parametrize("variant", ROUTE_VARIANTS)
@pytest.mark.parametrize("operation_id", tuple(OPERATIONS))
def test_route(variant, operation_id, tmp_path, monkeypatch):
    case_id = f"{variant}__{operation_id}"
    registered = OPERATIONS[operation_id]
    evidence = tmp_path / 'evidence'
    evidence.mkdir(parents=True, exist_ok=True)
    f = Fixture(tmp_path / 'run', case_id=case_id, query_settings={'timeout_ms': 30000})
    outcome = {'case_id': case_id, 'status': 'FAIL', 'additional_driver_executions': 0,
               'operation_id': operation_id, 'variant': variant,
               'registry_sha256': hashlib.sha256(REGISTRY_PATH.read_bytes()).hexdigest(), 'responses': []}
    clients = []
    try:
        app, client = client_for(f, fixed_context=variant == 'invalid_id')
        clients.append(client)
        outcome['openapi_operation'] = check_metadata(app, registered)
        if variant == 'metadata':
            assert analysis_calls(f.log) == []
            outcome['status'] = 'PASS'
            return
        oracle = json.loads(ORACLE_PATH.read_text())['questions']['Q04']
        values = publish(f, RequestProposal.model_validate(oracle['proposal']))
        value = values[operation_id]
        url = registered['path'].replace('{workspace_id}', 'w_demo').replace('{id}', value.object_id)
        before = read_log(f.log)

        def get(path, target=client):
            response = target.get(path)
            outcome['responses'].append({'path': path, 'status': response.status_code, 'body': response.json()})
            assert response.headers['content-type'] == registered['content_type']
            return response

        if variant == 'success':
            response = get(url)
            assert response.status_code == 200, response.text
            returned = MODELS[operation_id].model_validate(response.json())
            assert returned == value
            assert response.headers['cache-control'] == 'no-store'
            result = values['result_read']
            assert result.rows == oracle['expected_rows']
            assert [column.model_dump(mode='json') for column in result.columns] == oracle['expected_columns']
            if operation_id == 'query_evidence_read':
                assert returned.redacted and returned.sql_template is None
                assert 'parameters' not in response.json()
        else:
            expected_code, expected_status = 'access_denied', 404
            if variant == 'cross_workspace':
                created = WorkspaceService(f.db, 'owner1').create_workspace(WorkspaceCreateInput(
                    workspace_id='w_side', label='other workspace', kind='synthetic_demo'), 'owner1')
                assert created.kind == 'ok'
                url = url.replace('/w_demo/', '/w_side/')
                # Also reject an injected context that belongs to the original workspace.
                _, fixed_client = client_for(f, fixed_context=True)
                clients.append(fixed_client)
                guarded = get(url, fixed_client)
                assert guarded.status_code == 404
            elif variant == 'not_found':
                url = url.rsplit('/', 1)[0] + '/absent_route_artifact'
            elif variant == 'fingerprint':
                policy = dict(f.graph['policy_fixture'])
                policy.update(version=3, object_id='policy_route_same_grants')
                policy['content_hash'] = content_hash('policy_release', policy)
                admin = f.auth.resolve_access(f.owner_sid, 'w_demo', 'admin').value
                changed = f.policies.publish_policy(PolicyPublishInput(base_policy_version=2,
                    policy=PolicyRelease.model_validate(policy)), admin)
                assert changed.kind == 'ok'
                expected_code, expected_status = 'stale_authorization', 409
            elif variant == 'invalid_id':
                expected_code, expected_status = 'invalid_contract', 422
                for path in (url.rsplit('/', 1)[0] + '/__invalid', url.replace('/w_demo/', '/BAD_WORKSPACE/')):
                    malformed = get(path)
                    assert malformed.status_code == 422
                    assert ErrorResponse.model_validate(malformed.json()).error.code == expected_code
                url = url.rsplit('/', 1)[0] + '/' + 'a' * 65
            elif variant == 'session_denied':
                client.cookies.clear()
                expected_status = 403
            elif variant == 'storage_unavailable':
                def unavailable():
                    raise OSError('test fault without transport exposure')
                monkeypatch.setattr(f.db, 'check', unavailable)
                expected_code, expected_status = 'storage_unavailable', 503
            else:
                raise AssertionError(variant)
            response = get(url)
            assert response.status_code == expected_status, response.text
            error = ErrorResponse.model_validate(response.json())
            assert error.error.code == expected_code and error.request_id is None
            assert error.error.safe_context.model_dump(mode='json') == {}
            if variant == 'cross_workspace':
                assert response.json() == guarded.json()
            assert 'rows' not in response.json() and 'facts' not in response.json()
        assert read_log(f.log) == before, 'HTTP reads must perform zero analytical executions'
        outcome['additional_driver_executions'] = 0
        outcome['query_execution_output'] = f.completed_outputs[0].model_dump(mode='json')
        outcome['status'] = 'PASS'
    finally:
        outcome['driver_events'] = read_log(f.log)
        outcome['child_pid'] = f.executor.last_child_pid
        outcome['child_exit'] = f.executor.last_child_exit
        (evidence / (case_id + '.json')).write_text(json.dumps(outcome, ensure_ascii=False, indent=2) + '\n')
        for client in clients:
            client.close()
        f.db.close()
