"""E5 contract-local HTTP bindings; runtime job authorization belongs to application."""
from copy import deepcopy
import json
from pathlib import Path
import re

from tools.contracts import check_openapi
from openbi.domain.errors import http_status

PRODUCT = Path(__file__).resolve().parents[3]
OPERATION_ID = 'job_clarification_read'
PATH = '/api/v1/workspaces/{workspace_id}/jobs/{id}/clarifications/{clarification_id}'


def registry():
    return json.loads(check_openapi.REGISTRY_FILE.read_text())


def operation(document, name=OPERATION_ID):
    return next(row for row in document['operations'] if row['operation_id'] == name)


def generated():
    document = registry()
    expected = check_openapi.build_local_openapi(document)
    expected_bytes = (json.dumps(expected, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()
    assert check_openapi.GENERATED_OPENAPI.read_bytes() == expected_bytes
    assert check_openapi.validate_refs(expected) > 0
    assert expected['x-openbi-contract-only'] is True
    return expected


def reject(mutate):
    changed = deepcopy(registry())
    mutate(changed)
    try:
        check_openapi.validate_registry(changed)
    except ValueError:
        return
    raise AssertionError('invalid HTTP binding accepted')


def check_registered():
    document = registry()
    row = operation(document)
    assert (row['method'], row['path'], row['owner'], row['response_type'], row['success_status']) == (
        'GET', PATH, 'application', 'ClarificationSet', 200)
    assert row['request_type'] is None and row['idempotency'] is None
    assert row['error_statuses'] == [403, 404, 409, 422, 503]
    assert all(document['common_errors'][str(status)] == 'ErrorResponse' for status in row['error_statuses'])
    assert http_status('access_denied', object_lookup=True) == 404
    assert http_status('stale_authorization') == 409
    fragment = generated()['paths'][PATH]['get']
    assert fragment['operationId'] == OPERATION_ID and 'requestBody' not in fragment
    assert fragment['responses']['200']['content']['application/json']['schema'] == {
        '$ref': '#/components/schemas/ClarificationSet'}
    assert set(fragment['responses']) == {'200', '403', '404', '409', '422', '503'}
    reject(lambda d: operation(d).update(response_type='JobSnapshot'))
    reject(lambda d: operation(d).update(success_status=202))
    reject(lambda d: operation(d).update(error_statuses=[403, 404, 422, 503]))
    reject(lambda d: operation(d).update(error_statuses=[999]))
    return {'response_type': 'ClarificationSet', 'operation_id': OPERATION_ID,
            'error_statuses': row['error_statuses'], 'request_body': False,
            'generated_binding_verified': True, 'negative_controls': 4,
            'runtime_authorization_tested': False}


def check_parameters():
    row = operation(registry())
    assert row['path_parameters'] == re.findall(r'\{([^{}]+)\}', PATH) == ['workspace_id', 'id', 'clarification_id']
    assert row['query_parameters'] == []
    fragment = generated()['paths'][PATH]['get']
    parameters = fragment['parameters']
    assert len(parameters) == 3
    source = check_openapi.schema_for('ID')
    doc = generated()
    for item, name in zip(parameters, row['path_parameters']):
        assert item['name'] == name and item['in'] == 'path' and item['required'] is True
        assert check_openapi._expanded_shape(item['schema'], doc) == check_openapi._expanded_shape(source, source)
    for missing in row['path_parameters']:
        reject(lambda d, missing=missing: operation(d).update(
            path_parameters=[name for name in row['path_parameters'] if name != missing]))
    reject(lambda d: operation(d)['path_parameters'].append('id'))
    return {'path_parameter_names': row['path_parameters'], 'required_id_parameters': 3,
            'generated_id_schemas_match': True, 'negative_controls': 4}


def check_auth():
    document = registry()
    row, answer = operation(document), operation(document, 'job_clarify')
    for field in ('mode', 'action', 'cookie'):
        assert row['auth'][field] == answer['auth'][field]
    assert row['auth']['mode'] == 'session_job_owner_current_acl' and row['auth']['cookie'] is True
    get = operation(document, 'job_read')['auth']
    for field in ('csrf', 'host_origin'):
        assert row['auth'][field] == get[field] is False
    assert generated()['paths'][PATH]['get']['x-openbi-auth'] == row['auth']
    for field, value in (('mode', 'session_job_acl'), ('mode', 'unregistered_mode'),
                         ('action', 'read'), ('cookie', False), ('csrf', True), ('host_origin', True)):
        reject(lambda d, field=field, value=value: operation(d)['auth'].update({field: value}))
    return {'same_job_clarify_mode_action_cookie': True, 'get_transport_convention': True,
            'auth': row['auth'], 'negative_controls': 6, 'new_auth_modes': 0}


def check_operation_counts():
    document = registry()
    checked = check_openapi.check_local()
    doc = generated()
    routes = {(method.upper(), path) for path, item in doc['paths'].items() for method in item}
    assert document['operation_count'] == len(document['operations']) == len(routes) == checked['operations'] == 24
    assert doc['x-openbi-operation-count'] == 24
    assert routes == check_openapi.EXPECTED_ROUTES
    assert len({row['operation_id'] for row in document['operations']}) == 24
    assert len(document['management_operations']) == checked['management_operations'] == 8
    reject(lambda d: d.update(operation_count=23))
    reject(lambda d: d.update(operation_count=True))
    reject(lambda d: d['operations'].pop())
    reject(lambda d: d['operations'].append(deepcopy(operation(d))))
    return {'http_operations': 24, 'management_operations': 8, 'generated_operations': len(routes),
            'negative_controls': 4, 'real_app_imported': False, 'integrated_pass': False}


def case_functions():
    return {
        'contract.HTTP.clarification_read_registered': check_registered,
        'contract.HTTP.clarification_read_parameters': check_parameters,
        'contract.HTTP.clarification_read_auth': check_auth,
        'contract.HTTP.operation_counts': check_operation_counts,
    }


import pytest


@pytest.mark.parametrize("case", list(case_functions().values()),
                         ids=[key.removeprefix("contract.") for key in case_functions()])
def test_contract_case(case):
    case()
