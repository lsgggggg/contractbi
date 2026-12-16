"""Strict first-batch ABI, version pins and declared capability checks."""
from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Literal

from .hashing import JSONValue, ROOT_KINDS, SAFE_INTEGER

CONTRACT_SCHEMA_VERSION = '1.0.0'
COMPILER_VERSION = '0.1.0'
RENDERER_VERSION = '0.1.0'
SCHEMA_VERSION = 1
Operator = Literal['sum', 'count', 'period_end', 'ratio_of_sums', 'weighted_mean', 'distinct_count']
Display = Literal['number', 'table', 'bar', 'line']
SUPPORTED_OPERATORS = frozenset({'sum', 'count', 'period_end'})
SUPPORTED_DISPLAYS = frozenset({'number', 'table', 'bar', 'line'})
SUPPORTED_DIALECTS = frozenset({'duckdb'})


def validate_schema_version(version: str, *, expected_kind: str | None = None) -> str:
    match = re.fullmatch(r'openbi/([a-z][a-z0-9_]*)/v([1-9][0-9]*)', version)
    if match is None:
        raise ValueError('unsupported_schema_version: invalid schema identifier')
    kind, major = match.groups()
    if int(major) != SCHEMA_VERSION:
        raise ValueError('unsupported_schema_version: unknown major')
    if kind not in ROOT_KINDS or (expected_kind is not None and kind != expected_kind):
        raise ValueError('unsupported_schema_version: unknown or mismatched object kind')
    return kind


def validate_contract_version(version: str) -> None:
    if version != CONTRACT_SCHEMA_VERSION:
        raise ValueError('unsupported_schema_version: strict ABI mismatch')


def validate_pins(pins: Mapping[str, JSONValue]) -> None:
    if set(pins) != {'source_snapshot_id', 'catalog_release_id', 'policy_version',
                     'compiler_version', 'contract_schema_version', 'renderer_version'}:
        raise ValueError('invalid_contract: strict VersionPins fields')
    abi = pins['contract_schema_version']
    if type(abi) is not str:
        raise ValueError('invalid_contract: contract ABI must be string')
    validate_contract_version(abi)
    if pins['compiler_version'] != COMPILER_VERSION or pins['renderer_version'] != RENDERER_VERSION:
        raise ValueError('unsupported_schema_version: consumer ABI mismatch')
    policy = pins['policy_version']
    if type(policy) is not int or policy < 1 or policy > SAFE_INTEGER:
        raise ValueError('invalid_contract: policy version must be positive integer')
    for key in ('source_snapshot_id', 'catalog_release_id'):
        value = pins[key]
        if type(value) is not str or re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', value) is None:
            raise ValueError('invalid_contract: invalid pinned ID')


def has_capability(category: str, value: str) -> bool:
    allowed = {'operator': SUPPORTED_OPERATORS, 'display': SUPPORTED_DISPLAYS,
               'dialect': SUPPORTED_DIALECTS}
    if category not in allowed:
        raise ValueError('invalid_contract: unknown capability category')
    return value in allowed[category]


def require_capability(category: str, value: str) -> None:
    if not has_capability(category, value):
        code = {'operator': 'unsupported_operator', 'display': 'unsupported_display',
                'dialect': 'unsupported_profile'}[category]
        raise ValueError(code + ': capability not implemented')


def capabilities() -> dict[str, JSONValue]:
    return {'contract_schema_version': CONTRACT_SCHEMA_VERSION,
            'compiler_version': COMPILER_VERSION, 'renderer_version': RENDERER_VERSION,
            'operators': sorted(SUPPORTED_OPERATORS), 'displays': sorted(SUPPORTED_DISPLAYS),
            'dialects': sorted(SUPPORTED_DIALECTS), 'max_metrics': 1, 'max_dimensions': 2,
            'semantic_edit': False, 'query_result_cache': False,
            'external_dialects': {'mysql': False, 'postgresql': False}}
