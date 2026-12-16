"""Compare all frozen contract transport fields on the actual onboarding APIRouter."""
import json
import pytest
from http_state import HTTPState, PRODUCT
from openbi.domain.contracts import ErrorResponse

OPERATIONS = ['catalog_read','connection_create','source_snapshot_read','data_import','catalog_publish']


@pytest.mark.parametrize('operation', OPERATIONS)
def test_http_registration(operation, tmp_path):
    state = HTTPState(tmp_path)
    try:
        registry = json.loads((PRODUCT/'contracts/http/operations.json').read_text())['operations']
        expected = next(row for row in registry if row['operation_id'] == operation)
        document = state.app.openapi()
        assert set(document['paths']) == {row['path'] for row in registry if row['owner'] == 'onboarding'}
        actual = document['paths'][expected['path']][expected['method'].lower()]
        assert actual['operationId'] == operation
        assert actual['x-openbi-owner'] == expected['owner']
        assert actual['x-openbi-privacy'] == expected['privacy']
        assert {key:actual['x-openbi-auth'].get(key) for key in expected['auth']} == expected['auth']
        assert not set(actual['x-openbi-auth']) - set(expected['auth'])
        statuses = {str(expected['success_status']):expected['response_type'],
                    **{str(s):'ErrorResponse' for s in expected['error_statuses']}}
        assert set(actual['responses']) == set(statuses)
        for status, name in statuses.items():
            assert actual['responses'][status]['content'][expected['content_type']]['schema']['$ref'] == f'#/components/schemas/{name}'
        parameters = actual.get('parameters', [])
        assert [p['name'] for p in parameters if p['in'] == 'path'] == expected['path_parameters']
        assert [p for p in parameters if p['in'] == 'query'] == expected['query_parameters'] == []
        for p in parameters:
            assert p['required'] and p['schema']['type'] == 'string'
            assert p['schema']['pattern'] == r'^[a-z][a-z0-9_-]{0,63}$'
        if expected['request_type']:
            assert actual['requestBody']['required']
            assert actual['requestBody']['content']['application/json']['schema']['$ref'] == f"#/components/schemas/{expected['request_type']}"
        else:
            assert 'requestBody' not in actual
        assert not any('idempotency' in p['name'].lower() for p in parameters)
    finally:
        state.close()


@pytest.mark.parametrize('operation', OPERATIONS)
def test_http_path_validation(operation, tmp_path):
    state = HTTPState(tmp_path)
    try:
        spec = next(row for row in json.loads((PRODUCT/'contracts/http/operations.json').read_text())['operations']
                    if row['operation_id'] == operation)
        path = spec['path'].format(workspace_id='BadPrivateInput',id='missing',snapshot_id='missing')
        response = state.client.request(spec['method'], path, json=state.connection().model_dump(mode='json')
            if operation == 'connection_create' else {'resource_ref':'res_data','manifest_ref':'res_manifest'}
            if operation == 'data_import' else {'draft_id':'missing','confirmation_id':'missing','base_catalog_release_id':None}
            if operation == 'catalog_publish' else None)
        assert response.status_code == 422
        assert ErrorResponse.model_validate(response.json()).error.code == 'invalid_contract'
        assert 'BadPrivateInput' not in response.text
    finally:
        state.close()
