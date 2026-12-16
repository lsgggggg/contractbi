# GENERATED from contracts/models; DO NOT EDIT.
"""Authoritative language-neutral constraints, subject to S1 route decision."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, TypeAlias, get_args, get_origin
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .timezones import TIMEZONE_NAMES

from pydantic import BaseModel, ConfigDict, Field, AfterValidator, model_validator
from pydantic.experimental.missing_sentinel import MISSING

def forbid_line_separators(value: str) -> str:
    if any(ch in value for ch in '\r\n\u2028\u2029'):
        raise ValueError('line separators not allowed')
    return value


def strict_pattern(pattern: str):
    return Field(strict=True, pattern=pattern, json_schema_extra={'not': {'pattern': '[\\r\\n\\u2028\\u2029]'}})


SAFE_INT = 9007199254740991
ID = Annotated[str, strict_pattern(r'^[a-z][a-z0-9_-]{0,63}$'), AfterValidator(forbid_line_separators)]
Hash = Annotated[str, strict_pattern(r'^sha256:[0-9a-f]{64}$'), AfterValidator(forbid_line_separators)]
Text = Annotated[str, Field(strict=True, max_length=2000)]
Title = Annotated[str, Field(strict=True, max_length=120)]
ShortText = Annotated[str, Field(strict=True, max_length=256)]
RequestText = Annotated[str, Field(strict=True, max_length=4000)]
Int = Annotated[int, Field(strict=True, ge=-SAFE_INT, le=SAFE_INT)]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0, le=SAFE_INT)]
PositiveInt = Annotated[int, Field(strict=True, ge=1, le=SAFE_INT)]
DecimalText = Annotated[str, strict_pattern(r'^-?(0|[1-9][0-9]*)(\.[0-9]+)?$'), AfterValidator(forbid_line_separators)]


def valid_date(value: str) -> str:
    date.fromisoformat(value)
    return value


def valid_instant(value: str) -> str:
    datetime.fromisoformat(value.replace('Z', '+00:00'))
    return value


def valid_timezone(value: str) -> str:
    if value not in TIMEZONE_NAMES:
        raise ValueError('invalid frozen IANA timezone name')
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError('invalid IANA timezone') from error
    return value


Date = Annotated[str, Field(strict=True, pattern=r'^\d{4}-\d{2}-\d{2}$', json_schema_extra={'format': 'date'}), AfterValidator(valid_date)]
Instant = Annotated[str, Field(strict=True, pattern=r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$', json_schema_extra={'format': 'date-time'}), AfterValidator(valid_instant)]
Timezone = Annotated[str, Field(strict=True, min_length=1, json_schema_extra={'format': 'iana-timezone', 'enum': list(TIMEZONE_NAMES)}), AfterValidator(valid_timezone)]
AbsolutePath = Annotated[str, Field(strict=True, pattern=r'^/[^\x00]*$')]
RelativePath = Annotated[str, Field(strict=True, min_length=1, pattern=r'^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[^\x00]+$')]
HTTPSURL = Annotated[str, Field(strict=True, pattern=r'^https://[^/@\s:]+(?::[0-9]+)?(?:/[^#\s]*)?$')]
LogicalType = Literal['string', 'integer', 'decimal', 'boolean', 'date', 'datetime']
Display = Literal['number', 'table', 'bar', 'line']
Locale = Literal['zh-CN', 'en']
Action = Literal['read', 'query', 'edit', 'admin']
JsonScalar: TypeAlias = str | Int | bool | None


class DTO(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, validate_default=True, serialize_by_alias=True, regex_engine='python-re')


    @model_validator(mode='before')
    @classmethod
    def strict_literals(cls, value):
        if isinstance(value, dict):
            for name, field in cls.model_fields.items():
                key = field.alias or name
                if key not in value:
                    continue
                extra = field.json_schema_extra
                if isinstance(extra, dict) and extra.get('uniqueItems') and isinstance(value[key], list):
                    if len(value[key]) != len(set(value[key])):
                        raise ValueError('set values must be unique: ' + key)
                if get_origin(field.annotation) is not Literal:
                    continue
                options = get_args(field.annotation)
                allowed_types = {type(v) for v in options}
                if type(value[key]) not in allowed_types:
                    raise ValueError('literal type mismatch: ' + key)
        return value


class Provenance(DTO):
    origin: Literal['synthetic', 'user', 'public', 'derived']
    producer: Text
    parents: list[ID]


class Envelope(DTO):
    schema_version: str
    object_id: ID
    workspace_id: ID
    provenance: Provenance


class VersionPins(DTO):
    source_snapshot_id: ID
    catalog_release_id: ID
    policy_version: PositiveInt
    compiler_version: ShortText
    contract_schema_version: Literal['1.0.0']
    renderer_version: ShortText


class FieldRef(DTO):
    table_id: ID
    column_id: ID


EvidenceKind = Literal['manual_confirmation', 'full_scan', 'sample', 'definition']


class EvidenceRef(DTO):
    evidence_id: ID
    kind: EvidenceKind
    content_hash: Hash
    scope: Text
    observed_at: Instant


class StringParam(DTO):
    type: Literal['string']
    value: ShortText


class IntegerParam(DTO):
    type: Literal['integer']
    value: Int


class DecimalParam(DTO):
    type: Literal['decimal']
    value: Annotated[DecimalText, Field(max_length=256)]


class BooleanParam(DTO):
    type: Literal['boolean']
    value: bool


class DateParam(DTO):
    type: Literal['date']
    value: Date


ParamValue = Annotated[StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam, Field(discriminator='type')]


class EqPredicate(DTO):
    dimension_id: ID
    op: Literal['eq']
    value: ParamValue


class InPredicate(DTO):
    dimension_id: ID
    op: Literal['in']
    values: Annotated[list[ParamValue], Field(min_length=1, max_length=100)]


Predicate = Annotated[EqPredicate | InPredicate, Field(discriminator='op')]


class TimeWindow(DTO):
    field_dimension_id: ID
    start: Date
    end: Date
    timezone: Timezone


class ColumnSpec(DTO):
    field_id: ID
    label: Text
    logical_type: LogicalType
    nullable: bool
    unit: ShortText | None


class Completeness(DTO):
    status: Literal['complete', 'empty', 'incomplete', 'truncated', 'coverage_unknown']
    expected_entities: NonNegativeInt | None
    observed_entities: NonNegativeInt | None
    missing_cells: NonNegativeInt
    reason_code: ShortText | None


class OutputRefs(DTO):
    plan_id: ID | None
    result_ids: list[ID]
    fact_set_id: ID | None
    document_id: ID | None
    version_id: ID | None
    run_binding_id: ID | None


ErrorCode = Literal['invalid_contract', 'unsupported_schema_version', 'unsupported_operator', 'unsupported_query_shape', 'unsupported_display', 'clarification_required', 'access_denied', 'stale_source', 'stale_catalog', 'stale_authorization', 'illegal_aggregation', 'unsafe_sql', 'invalid_bindings', 'model_unavailable', 'invalid_model_output', 'model_timeout', 'query_timeout', 'resource_limit', 'source_unavailable', 'version_conflict', 'run_binding_conflict', 'idempotency_conflict', 'storage_unavailable', 'interrupted', 'import_rejected', 'unsupported_profile', 'unsupported_policy', 'missing_prerequisite', 'disk_pressure', 'unsafe_data_dir', 'port_in_use', 'init_failed', 'not_ready', 'config_drift', 'config_conflict', 'schema_drift']


class SafeContext(DTO):
    workspace_id: ID | MISSING = MISSING
    object_id: ID | MISSING = MISSING
    request_id: ID | MISSING = MISSING
    job_id: ID | MISSING = MISSING
    stage: ShortText | MISSING = MISSING


class ErrorInfo(DTO):
    code: ErrorCode
    retryable: bool
    message_key: ShortText
    safe_context: SafeContext


class BudgetReceipt(DTO):
    attempts_reserved: NonNegativeInt
    attempts_used: NonNegativeInt
    input_tokens: NonNegativeInt | None
    output_tokens: NonNegativeInt | None
    usage_status: Literal['known', 'unknown', 'not_called']
