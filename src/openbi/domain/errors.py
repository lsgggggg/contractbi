"""Closed error vocabulary and transport/wrapper mappings (v4 section 3.10)."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Literal, get_args

# contracts/models/common.py is authoritative; this runtime module consumes its
# generated definition instead of maintaining a second Literal vocabulary.
from .contracts.common import ErrorCode

ERROR_CODES: frozenset[str] = frozenset(get_args(ErrorCode))
WrapperStatus = Literal['PASS', 'FAIL', 'PARTIAL', 'PENDING_ENV']
WRAPPER_EXIT: dict[WrapperStatus, int] = {'PASS': 0, 'FAIL': 1, 'PENDING_ENV': 2, 'PARTIAL': 3}
_PRIORITY: dict[WrapperStatus, int] = {'PASS': 0, 'PENDING_ENV': 1, 'PARTIAL': 2, 'FAIL': 3}

_HTTP: dict[ErrorCode, int] = {
    'invalid_contract': 422, 'unsupported_schema_version': 422,
    'unsupported_operator': 422, 'unsupported_query_shape': 422,
    'unsupported_display': 422, 'clarification_required': 409,
    'access_denied': 403, 'stale_source': 409, 'stale_catalog': 409,
    'stale_authorization': 409, 'illegal_aggregation': 422, 'unsafe_sql': 422,
    'invalid_bindings': 422, 'model_unavailable': 503, 'invalid_model_output': 502,
    'model_timeout': 504, 'query_timeout': 504, 'resource_limit': 503,
    'source_unavailable': 503, 'version_conflict': 409, 'run_binding_conflict': 409,
    'idempotency_conflict': 409, 'storage_unavailable': 503, 'interrupted': 503,
    'import_rejected': 422, 'unsupported_profile': 422, 'unsupported_policy': 422,
    'missing_prerequisite': 503, 'disk_pressure': 503, 'unsafe_data_dir': 503,
    'port_in_use': 503, 'init_failed': 503, 'not_ready': 503, 'config_drift': 409,
    'schema_drift': 409, 'config_conflict': 409,
}


def validate_error_code(code: str) -> ErrorCode:
    if code not in ERROR_CODES:
        raise ValueError('invalid_contract: unknown error code')
    # Every member is narrowed by the closed vocabulary above.
    from typing import cast
    return cast(ErrorCode, code)


def http_status(code: ErrorCode, *, cross_workspace: bool = False,
                object_lookup: bool = False) -> int:
    """Cross-workspace or unreadable object lookup must not reveal existence."""
    validate_error_code(code)
    if code == 'access_denied' and (cross_workspace or object_lookup):
        return 404
    return _HTTP[code]


def wrapper_exit(status: WrapperStatus) -> int:
    if status not in WRAPPER_EXIT:
        raise ValueError('invalid_contract: unknown wrapper status')
    return WRAPPER_EXIT[status]


def combine_statuses(statuses: Iterable[WrapperStatus]) -> WrapperStatus:
    """FAIL > PARTIAL > PENDING_ENV > PASS. Empty collection is PARTIAL."""
    values = list(statuses)
    if not values:
        return 'PARTIAL'
    for value in values:
        wrapper_exit(value)
    return max(values, key=lambda value: _PRIORITY[value])


def action_exit(code: ErrorCode) -> int:
    """Action CLI classification; raw refusal is not a test-case failure."""
    validate_error_code(code)
    if code in ('missing_prerequisite', 'disk_pressure', 'unsafe_data_dir'):
        return 2
    if code in ('invalid_contract', 'unsupported_schema_version', 'unsupported_profile'):
        return 3
    return 1
