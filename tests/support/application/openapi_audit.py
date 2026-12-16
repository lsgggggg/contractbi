"""Audit a supplied app OpenAPI surface against contract, with the E7 null rule.

This helper does not create an app, start a server or exercise HTTP behavior.
Schema equality belongs to contract; E7 applies only to registered extensions.
"""
from __future__ import annotations

from functools import lru_cache
import importlib.util
import json
import math
from pathlib import Path
import sys


PRODUCT = Path(__file__).resolve().parents[3]
HTTP_METHODS = frozenset({'get', 'post', 'put', 'patch', 'delete', 'head', 'options', 'trace'})
PATH_FIELDS = frozenset({'$ref', 'summary', 'description', 'servers', 'parameters'})
MISSING = object()


@lru_cache(maxsize=1)
def _contract():
    source = PRODUCT / 'tools/contracts/check_openapi.py'
    spec = importlib.util.spec_from_file_location('_openbi_application_contract_openapi', source)
    if spec is None or spec.loader is None:
        raise ImportError('contract OpenAPI audit module is unavailable')
    module = importlib.util.module_from_spec(spec)
    # contract sets its import root and bytecode policy when loaded. Preserve those
    # caller settings after its own contracts have been imported.
    previous_path, previous_bytecode = list(sys.path), sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = previous_path
        sys.dont_write_bytecode = previous_bytecode
    return module


def _safe(value):
    """Keep refusal evidence JSON-safe even for a malformed supplied schema."""
    if value is MISSING:
        return {'missing': True}
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if isinstance(value, dict):
        return {str(key): _safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value]
    return {'invalid_json_type': type(value).__name__}


def _compare(actual, expected, field, errors, omitted):
    if actual is MISSING:
        if expected is None:
            omitted.append(field)
        else:
            errors.append(field + ': required value is missing')
        return
    if type(actual) is not type(expected):
        errors.append(field + ': type differs')
        return
    if isinstance(expected, dict):
        for key in actual:
            if key not in expected:
                errors.append(field + '.' + str(key) + ': unexpected key')
        for key, value in expected.items():
            _compare(actual.get(key, MISSING), value, field + '.' + key, errors, omitted)
    elif isinstance(expected, list):
        if len(actual) != len(expected):
            errors.append(field + ': list length differs')
        for index, (value, wanted) in enumerate(zip(actual, expected)):
            _compare(value, wanted, field + '[' + str(index) + ']', errors, omitted)
    elif actual != expected:
        errors.append(field + ': value differs')


def _route_rows(routes):
    return [{'method': method, 'path': path} for method, path in sorted(routes)]


def audit(schema) -> dict:
    registry = json.loads((PRODUCT / 'contracts/http/operations.json').read_text(encoding='utf-8'))
    operations = registry['operations']
    expected_routes = {(row['method'].upper(), row['path']) for row in operations}
    expected_paths = {path for _, path in expected_routes}
    schema_errors, surface_errors, metadata_errors = [], [], []
    schema_check = None
    try:
        # contract's actual signature is (document, registry), not (app) or (schema).
        schema_check = _contract().validate_app_openapi(schema, registry)
        if schema_check.get('status') != 'PASS':
            schema_errors.append('contract schema validation did not return PASS')
    except Exception as error:
        schema_errors.append('contract schema validation: ' + str(error))

    paths = schema.get('paths', {}) if isinstance(schema, dict) else {}
    if not isinstance(paths, dict):
        surface_errors.append('paths must be an object')
        paths = {}
    actual_routes = set()
    for path, item in paths.items():
        if not isinstance(path, str) or not isinstance(item, dict):
            surface_errors.append('path item must have a string path and an object value')
            continue
        for method in item:
            if not isinstance(method, str):
                surface_errors.append(path + ': path item key must be a string')
            elif method in HTTP_METHODS:
                actual_routes.add((method.upper(), path))
            elif method not in PATH_FIELDS and not method.startswith('x-'):
                surface_errors.append(path + ': unregistered path item field ' + method)
    missing_routes, extra_routes = expected_routes - actual_routes, actual_routes - expected_routes
    actual_paths = {path for path in paths if isinstance(path, str)}
    missing_paths, extra_paths = expected_paths - actual_paths, actual_paths - expected_paths
    surface_matches = not (surface_errors or missing_routes or extra_routes or missing_paths or extra_paths)
    if len(operations) != 24 or registry.get('operation_count') != 24 or len(expected_routes) != 24:
        surface_matches = False
        surface_errors.append('contract registry must declare exactly 24 unique operations')

    evidence = []
    for row in operations:
        method, path = row['method'].upper(), row['path']
        item = paths.get(path, {})
        operation = item.get(method.lower(), MISSING) if isinstance(item, dict) else MISSING
        present = isinstance(operation, dict)
        errors, omitted = [], []
        actual = operation if present else {}
        _compare(actual.get('operationId', MISSING), row['operation_id'], 'operationId', errors, omitted)
        operation_id_matches = not errors
        expected_extensions = {'x-openbi-' + key: row[key]
                               for key in ('owner', 'auth', 'privacy', 'idempotency')}
        actual_extensions = {key: value for key, value in actual.items()
                             if isinstance(key, str) and key.startswith('x-openbi-')}
        _compare(actual_extensions, expected_extensions, 'extensions', errors, omitted)
        if not present:
            errors.insert(0, 'registered operation is missing or not an object')
        route_matches = not errors
        metadata_errors.extend(row['operation_id'] + ': ' + message for message in errors)
        evidence.append({'method': method, 'path': path, 'operation_id': row['operation_id'],
            'owner': row['owner'], 'present': present, 'operation_id_matches': operation_id_matches,
            'metadata_matches': route_matches, 'expected_extensions': expected_extensions,
            'actual_extensions': _safe(actual_extensions),
            'actual_operation_id': _safe(actual.get('operationId', MISSING)),
            'omitted_null_fields': omitted, 'errors': errors})
    return _safe({'expected_operations': len(operations), 'actual_operations': len(actual_routes),
        'schema_errors': schema_errors, 'schema_check': schema_check,
        'surface_matches': surface_matches, 'surface_errors': surface_errors,
        'metadata_matches': surface_matches and not metadata_errors,
        'metadata_errors': metadata_errors, 'missing_routes': _route_rows(missing_routes),
        'extra_routes': _route_rows(extra_routes), 'missing_paths': sorted(missing_paths),
        'extra_paths': sorted(extra_paths), 'routes': evidence})
