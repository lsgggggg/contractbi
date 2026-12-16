# GENERATED from contracts/models; DO NOT EDIT.
"""Twenty immutable root DTOs. The sole source after S1 route B signoff."""
from __future__ import annotations
from typing import Annotated, Literal
from pydantic import Field
from .common import *


class ScopeEntry(DTO):
    table_id: ID
    column_ids: Annotated[list[ID], Field(min_length=1)]


class ConnectionSpec(Envelope):
    schema_version: Literal['openbi/connection_spec/v1']
    kind: Literal['duckdb', 'csv_import']
    location_ref: ID
    secret_ref: ID | MISSING = MISSING
    scope: Annotated[list[ScopeEntry], Field(min_length=1)]
    read_only: Literal[True]
    sample_limit: Annotated[Int, Field(ge=0, le=100)]
    egress: Literal['metadata_only', 'none']


class PhysicalColumn(DTO):
    column_id: ID
    physical_name: Annotated[str, Field(max_length=128, min_length=1)]
    logical_type: LogicalType
    nullable: bool


class PhysicalTable(DTO):
    table_id: ID
    physical_schema: Annotated[str, Field(max_length=128, min_length=1)]
    physical_name: Annotated[str, Field(max_length=128, min_length=1)]
    columns: list[PhysicalColumn]
    primary_key: list[ID]
    row_count: NonNegativeInt | None
    uniqueness: Literal['verified_full', 'unknown']


class SourceSnapshot(Envelope):
    schema_version: Literal['openbi/source_snapshot/v1']
    connection_id: ID
    data_revision: ID
    captured_at: Instant
    content_hash: Hash
    tables: list[PhysicalTable]


class FieldExpression(DTO):
    kind: Literal['field']
    field: FieldRef


class RowsExpression(DTO):
    kind: Literal['rows']
    table_id: ID


class DimensionOps(DTO):
    dimension_id: ID
    operators: list[Literal['sum', 'count', 'period_end']]


class ContractTime(DTO):
    dimension_id: ID
    rule: Literal['range_sum', 'exact_period_end', 'row_count']
    timezone: Timezone


class ContractRecord(Envelope):
    schema_version: Literal['openbi/contract_record/v1']
    metric_id: ID
    revision: PositiveInt
    source_snapshot_id: ID
    family: Literal['flow', 'snapshot', 'row_count']
    expression: Annotated[FieldExpression | RowsExpression, Field(discriminator='kind')]
    unit: ShortText
    grain: Annotated[list[ID], Field(min_length=1)]
    dimension_ops: list[DimensionOps]
    time: ContractTime
    null_policy: Literal['propagate', 'not_applicable']
    empty_policy: Literal['null', 'zero']
    confirmation: Literal['draft', 'confirmed', 'revoked']
    evidence: Annotated[list[EvidenceRef], Field(min_length=1)]
    guarantee_status: Literal['none']


class CatalogDimension(DTO):
    dimension_id: ID
    field: FieldRef
    label: Text
    entity_domain: list[ShortText] | None


class CatalogMetric(DTO):
    metric_id: ID
    contract_id: ID
    label: Annotated[Text, Field(min_length=1)]

    @model_validator(mode='after')
    def nonblank_label(self):
        if not self.label.strip():
            raise ValueError('metric label must be nonblank')
        return self


class CatalogRelease(Envelope):
    schema_version: Literal['openbi/catalog_release/v1']
    release_no: PositiveInt
    source_snapshot_id: ID
    contract_ids: Annotated[list[ID], Field(min_length=1)]
    metrics: list[CatalogMetric]
    dimensions: list[CatalogDimension]
    relations: Annotated[list[str], Field(max_length=0)]
    status: Literal['draft', 'published', 'revoked']
    approved_by: ID | None
    published_at: Instant | None
    content_hash: Hash

    @model_validator(mode='after')
    def metric_contract_pairs(self):
        contracts = [entry.contract_id for entry in self.metrics]
        metrics = [entry.metric_id for entry in self.metrics]
        if (len(set(self.contract_ids)) != len(self.contract_ids)
                or len(set(contracts)) != len(contracts)
                or len(set(metrics)) != len(metrics)
                or set(contracts) != set(self.contract_ids)):
            raise ValueError('metrics must correspond one-to-one with contract_ids')
        return self


class Attribute(DTO):
    name: ID
    value: Text


class AccessContext(Envelope):
    schema_version: Literal['openbi/access_context/v1']
    actor_id: ID
    groups: list[ID]
    attributes: list[Attribute]
    auth_version: PositiveInt
    policy_version: PositiveInt
    permission_fingerprint: Hash
    identity_mode: Literal['local_owner', 'synthetic']


class PolicyEntry(DTO):
    actor_id: ID
    actions: Annotated[list[Action], Field(json_schema_extra={'uniqueItems': True})]
    metric_ids: Annotated[list[ID], Field(json_schema_extra={'uniqueItems': True})]
    column_ids: Annotated[list[ID], Field(json_schema_extra={'uniqueItems': True})]
    row_filters: list[Predicate]


class PolicyRelease(Envelope):
    schema_version: Literal['openbi/policy_release/v1']
    version: PositiveInt
    default: Literal['deny']
    grants: list[PolicyEntry]
    denies: list[PolicyEntry]
    synthetic_only: bool
    content_hash: Hash


class RequestProposal(Envelope):
    schema_version: Literal['openbi/request_proposal/v1']
    intent: Literal['query']
    metric_ids: Annotated[list[ID], Field(min_length=1, max_length=4)]
    dimension_ids: Annotated[list[ID], Field(max_length=2)]
    filters: list[Predicate]
    time: TimeWindow | None
    operator: Literal['sum', 'count', 'period_end', 'ratio_of_sums', 'weighted_mean', 'distinct_count']
    display: Display
    title: Title | MISSING = MISSING


class ScenarioPayload(DTO):
    scenario_id: ID


class StructuredPayload(DTO):
    proposal: RequestProposal


class LivePayload(DTO):
    text: RequestText
    provider_id: ID


class SubmissionBase(Envelope):
    schema_version: Literal['openbi/request_submission/v1']
    locale: Locale
    output_mode: Literal['number', 'dashboard', 'both']


class OfflineSubmission(SubmissionBase):
    mode: Literal['offline_scenario']
    payload: ScenarioPayload


class StructuredSubmission(SubmissionBase):
    mode: Literal['structured']
    payload: StructuredPayload


class LiveSubmission(SubmissionBase):
    mode: Literal['live']
    payload: LivePayload


RequestSubmission = Annotated[OfflineSubmission | StructuredSubmission | LiveSubmission, Field(discriminator='mode')]


class Restyle(DTO):
    kind: Literal['restyle']
    title: Title | MISSING = MISSING
    color_token: Literal['ink', 'slate', 'blue'] | MISSING = MISSING
    show_labels: bool | MISSING = MISSING
    display: Literal['table', 'bar', 'line'] | MISSING = MISSING


class SwitchTable(DTO):
    kind: Literal['switch_table']


class EditProposal(Envelope):
    schema_version: Literal['openbi/edit_proposal/v1']
    dashboard_id: ID
    base_version_id: ID
    target_widget_id: ID
    action: Annotated[Restyle | SwitchTable, Field(discriminator='kind')]


class TimeOption(DTO):
    option_id: ID
    label: Text
    value: TimeWindow


class MetricOption(DTO):
    option_id: ID
    label: Text
    value: ID


class DisplayOption(DTO):
    option_id: ID
    label: Text
    value: Display


class TimeQuestion(DTO):
    question_id: ID
    slot: Literal['time']
    message_key: ShortText
    options: list[TimeOption]


class MetricQuestion(DTO):
    question_id: ID
    slot: Literal['metric']
    message_key: ShortText
    options: list[MetricOption]


class DisplayQuestion(DTO):
    question_id: ID
    slot: Literal['display']
    message_key: ShortText
    options: list[DisplayOption]


class Answer(DTO):
    question_id: ID
    option_id: ID


class ClarificationSet(Envelope):
    schema_version: Literal['openbi/clarification_set/v1']
    request_id: ID
    catalog_release_id: ID
    auth_version: PositiveInt
    expires_at: Instant
    questions: list[Annotated[TimeQuestion | MetricQuestion | DisplayQuestion, Field(discriminator='slot')]]
    answered: list[Answer]


class Dependency(DTO):
    from_: ID = Field(alias='from')
    to: ID


class GovernedPlan(Envelope):
    schema_version: Literal['openbi/governed_plan/v1']
    request_id: ID
    proposal_id: ID
    pins: VersionPins
    query_ids: Annotated[list[ID], Field(min_length=1)]
    dependencies: list[Dependency]
    contract_ids: Annotated[list[ID], Field(min_length=1)]
    access_context_id: ID
    permit_id: Literal[None]
    guarantee_status: Literal['none']


class OrderBy(DTO):
    field_id: ID
    direction: Literal['asc', 'desc']


class Coverage(DTO):
    dimension_id: ID
    expected_domain: list[ShortText]


class QueryIR(Envelope):
    schema_version: Literal['openbi/query_ir/v1']
    plan_id: ID
    source_snapshot_id: ID
    metric_id: ID
    operator: Literal['sum', 'count', 'period_end']
    dimension_ids: list[ID]
    filters: list[Predicate]
    time: TimeWindow
    order_by: list[OrderBy]
    limit: Annotated[Int, Field(ge=1, le=1000)]
    policy_context_id: ID
    coverage: Coverage | None


class BoundParameter(DTO):
    name: ID
    value: ParamValue
    origin: Literal['user', 'policy', 'system']


class ExecutionBundle(Envelope):
    schema_version: Literal['openbi/execution_bundle/v1']
    plan_id: ID
    query_id: ID
    connection_id: ID
    dialect: Literal['duckdb']
    sql_template: str
    parameters: list[BoundParameter]
    pins: VersionPins
    authorization_fingerprint: Hash
    ast_hash: Hash
    timeout_ms: PositiveInt
    max_rows: Annotated[Int, Field(ge=1, le=1000)]
    probe_max_rows: Annotated[Int, Field(ge=2, le=1001)]
    max_bytes: PositiveInt


class QueryEvidence(Envelope):
    schema_version: Literal['openbi/query_evidence/v1']
    query_id: ID
    plan_id: ID
    metric_ids: list[ID]
    contract_ids: list[ID]
    pins: VersionPins
    dialect: Literal['duckdb']
    sql_template: str | None
    parameter_names: list[ID]
    explanation_codes: list[ShortText]
    ast_hash: Hash
    redacted: Literal[True]


class CellQuality(DTO):
    row_index: NonNegativeInt
    field_id: ID
    status: Literal['complete', 'missing', 'incomplete']


class ResultEnvelope(Envelope):
    schema_version: Literal['openbi/result_envelope/v1']
    execution_id: ID
    query_id: ID
    data_revision: ID
    pins: VersionPins
    as_of: Instant
    columns: Annotated[list[ColumnSpec], Field(min_length=1)]
    rows: Annotated[list[list[JsonScalar]], Field(max_length=1000)]
    row_count: Annotated[NonNegativeInt, Field(le=1000)]
    completeness: Completeness
    cell_quality: list[CellQuality]
    authorization_fingerprint: Hash


class Fact(DTO):
    fact_id: ID
    kind: Literal['scalar', 'cell']
    row_index: NonNegativeInt
    field_id: ID
    value: JsonScalar
    unit: ShortText | None


class FactSet(Envelope):
    schema_version: Literal['openbi/fact_set/v1']
    result_id: ID
    completeness: Completeness
    facts: list[Fact]


class Binding(DTO):
    role: Literal['x', 'y', 'value', 'detail']
    field_id: ID


class Grid(DTO):
    x: NonNegativeInt
    y: NonNegativeInt
    w: PositiveInt
    h: PositiveInt


class Style(DTO):
    color_token: Literal['ink', 'slate', 'blue']
    show_labels: bool


class Widget(DTO):
    widget_id: ID
    type: Display
    title: Title
    query_id: ID
    bindings: list[Binding]
    grid: Grid
    style: Style


class DashboardDocument(Envelope):
    schema_version: Literal['openbi/dashboard_document/v1']
    title: Title
    catalog_release_id: ID
    renderer_version: ShortText
    query_ids: Annotated[list[ID], Field(min_length=1)]
    widgets: Annotated[list[Widget], Field(min_length=1, max_length=4)]
    locale: Locale


class DocumentVersion(Envelope):
    schema_version: Literal['openbi/document_version/v1']
    dashboard_id: ID
    parent_version_id: ID | None
    base_version_id: ID | None
    document_snapshot: DashboardDocument
    recipe_plan_ids: Annotated[list[ID], Field(min_length=1)]
    created_by: ID
    created_at: Instant
    change_kind: Literal['create', 'restyle', 'switch_table']
    content_hash: Hash


JobState = Literal['created', 'running', 'waiting_clarification', 'completed', 'failed', 'cancelled', 'interrupted']
JobOutcome = Literal['answered', 'clarification', 'denied', 'unsupported', 'invalid', 'timeout', 'cancelled', 'interrupted']


class JobSnapshot(Envelope):
    schema_version: Literal['openbi/job_snapshot/v1']
    request_id: ID
    state: JobState
    outcome: JobOutcome | None
    mode: Literal['offline_scenario', 'structured', 'live']
    output_mode: Literal['number', 'dashboard', 'both']
    outputs: OutputRefs
    clarification_id: ID | None
    error: ErrorInfo | None
    budget: BudgetReceipt
    last_seq: NonNegativeInt


class TaskEvent(Envelope):
    schema_version: Literal['openbi/task_event/v1']
    job_id: ID
    request_id: ID
    seq: PositiveInt
    stage: Literal['accepted', 'understanding', 'planning', 'compiling', 'executing', 'binding', 'committing', 'terminal']
    kind: Literal['state_changed', 'artifact_ready', 'clarification', 'error', 'heartbeat']
    state: JobState
    artifact_ref: ID | None
    error: ErrorInfo | None
    occurred_at: Instant
