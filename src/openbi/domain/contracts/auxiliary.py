# GENERATED from contracts/models; DO NOT EDIT.
"""Typed management, HTTP, internal protocol, tool and quality DTOs."""
from __future__ import annotations
from typing import Annotated, Generic, Literal, TypeVar
from pydantic import Field
from .common import *
from .roots import *

T = TypeVar('T')
FileHash = Annotated[str, strict_pattern(r'^[0-9a-f]{64}$'), AfterValidator(forbid_line_separators)]
CaseStatus = Literal['PASS', 'FAIL', 'PENDING_ENV', 'PARTIAL', 'SKIP', 'NOT_RUN']


PackID = Annotated[str, strict_pattern(r'^[a-z][a-z0-9-]{0,63}$'), AfterValidator(forbid_line_separators)]
_PRERELEASE = r'(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)'
PackVersion = Annotated[str, strict_pattern(
    r'^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)'
    + r'(?:-' + _PRERELEASE + r'(?:\.' + _PRERELEASE + r')*)?'
    + r'(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$'), AfterValidator(forbid_line_separators)]
PackReferenceClock = Annotated[str, strict_pattern(
    r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]'
    r'(?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])$'),
    Field(json_schema_extra={'format': 'date-time'}), AfterValidator(valid_instant)]
PackRelativePath = Annotated[RelativePath, strict_pattern(
    r'^(?!/)(?!.*(?:^|/)\.\.(?:/|$))(?![A-Za-z][A-Za-z0-9+.-]*:)[^\\\x00-\x1f\x7f]+$'),
    AfterValidator(forbid_line_separators)]


class SamplePackFile(DTO):
    relative_path: PackRelativePath
    sha256: FileHash
    table_id: ID
    encoding: Literal['utf-8']
    format: Literal['csv']


class SamplePackColumn(PhysicalColumn):
    table_id: ID
    unit: ShortText | None


class SamplePackPrimaryKey(DTO):
    table_id: ID
    column_ids: list[ID]


class SamplePackProvenance(DTO):
    origin: Literal['synthetic']
    generator_id: ID | None
    attribution_ref: PackRelativePath


class SamplePackManifest(DTO):
    schema_version: Literal['openbi/sample_pack/v1']
    pack_id: PackID
    pack_version: PackVersion
    profile: Literal['tiny']
    seed: Int
    reference_clock: PackReferenceClock
    timezone: Timezone
    files: list[SamplePackFile]
    columns: list[SamplePackColumn]
    primary_keys: list[SamplePackPrimaryKey]
    contracts: list[ContractRecord]
    dimensions: list[CatalogDimension]
    policy_template: PolicyRelease
    scenario_refs: list[PackRelativePath]
    provenance: SamplePackProvenance


class WorkspaceCreateInput(DTO):
    workspace_id: ID
    label: Text
    kind: Literal['private', 'synthetic_demo']


class WorkspaceReceipt(DTO):
    workspace_id: ID
    kind: Literal['private', 'synthetic_demo']
    owner_actor_id: ID
    policy_version: PositiveInt
    reused: bool


class ResourceRegisterInput(DTO):
    resource_id: ID
    workspace_id: ID
    kind: Literal['csv', 'manifest', 'duckdb']
    absolute_path: AbsolutePath
    expected_file_hash: Hash


class ResourceRecord(DTO):
    resource_id: ID
    workspace_id: ID
    kind: Literal['csv', 'manifest', 'duckdb']
    canonical_path: AbsolutePath
    device_id: ShortText
    file_id: ShortText
    content_hash: Hash
    registered_by: ID
    registered_at: Instant
    read_only: Literal[True]


class PublicResource(DTO):
    resource_id: ID
    workspace_id: ID
    kind: Literal['csv', 'manifest', 'duckdb']
    content_hash: Hash


class CatalogDraft(DTO):
    draft_id: ID
    source_snapshot_id: ID
    contract_ids: list[ID]
    dimensions: list[CatalogDimension]
    content_hash: Hash
    state: Literal['draft', 'confirmed', 'published']


class CatalogApproval(DTO):
    draft_id: ID
    draft_hash: Hash
    contract_ids: list[ID]
    evidence_ids: list[ID]
    decision: Literal['confirm']
    note: Text


class ConfirmationRecord(DTO):
    approval: CatalogApproval
    approved_by: ID
    approved_at: Instant


class PublishReceipt(DTO):
    draft_id: ID
    catalog_release_id: ID
    source_snapshot_id: ID
    policy_version: PositiveInt
    active: bool


class EvidenceRecord(DTO):
    evidence_id: ID
    kind: EvidenceKind
    content_hash: Hash
    scope: Text
    observed_at: Instant
    content_artifact_id: ID
    visibility: Literal['admin', 'authorized_metadata']


class ConnectionRecord(DTO):
    connection: ConnectionSpec
    resource_id: ID
    content_hash: Hash


class ArtifactACL(DTO):
    workspace_id: ID
    owner_actor_id: ID
    readers: list[ID]
    required_metric_ids: list[ID]
    required_column_ids: list[ID]
    authorization_fingerprint: Hash | None


class QueryRecipe(DTO):
    recipe_id: ID
    document_query_id: ID
    proposal: RequestProposal
    initial_plan_id: ID
    initial_pins: VersionPins
    contract_ids: list[ID]
    semantic_signature: Hash


class ExecutionRecord(DTO):
    execution_id: ID
    job_id: ID
    query_id: ID
    plan_id: ID
    pins: VersionPins
    data_revision: ID
    authorization_fingerprint: Hash
    state: Literal['running', 'completed', 'failed', 'cancelled']
    started_at: Instant
    ended_at: Instant | None
    result_id: ID | None
    error: ErrorInfo | None
    observed_rows: NonNegativeInt
    materialized_rows: NonNegativeInt
    observed_bytes: NonNegativeInt


class PublicAttempt(DTO):
    attempt_id: ID
    job_id: ID
    ordinal: PositiveInt
    purpose: Literal['initial', 'repair']
    provider_id: ID
    started_at: Instant
    ended_at: Instant | None
    outcome: Literal['reserved', 'succeeded', 'failed', 'timeout', 'cancelled']
    input_tokens: NonNegativeInt | None
    output_tokens: NonNegativeInt | None
    usage_status: Literal['known', 'unknown', 'not_called']
    error: ErrorInfo | None


class ModelAttempt(PublicAttempt):
    request_hash: Hash


class LocalSessionInput(DTO):
    bootstrap_token: ShortText


class SyntheticSessionInput(DTO):
    actor_id: ID
    workspace_id: ID


class SessionView(DTO):
    actor_id: ID
    workspace_id: ID | None
    identity_mode: Literal['local_owner', 'synthetic']
    auth_version: PositiveInt
    csrf_token: ShortText
    expires_at: Instant


class ClarificationAnswer(DTO):
    clarification_id: ID
    answers: list[Answer]


class CancelInput(DTO):
    pass


class PolicyPublishInput(DTO):
    base_policy_version: PositiveInt
    policy: PolicyRelease


class PolicyReceipt(DTO):
    policy_release_id: ID
    policy_version: PositiveInt
    affected_actor_ids: list[ID]


class Ok(DTO, Generic[T]):
    kind: Literal['ok']
    value: T


class Err(DTO):
    kind: Literal['error']
    error: ErrorInfo


type ServiceResult[T] = Annotated[Ok[T] | Err, Field(discriminator='kind')]


class Clarified(DTO):
    kind: Literal['clarification']
    value: ClarificationSet


class Unsupported(DTO):
    kind: Literal['unsupported']
    error: ErrorInfo


class Denied(DTO):
    kind: Literal['denied']
    error: ErrorInfo


type PlanResult[T] = Annotated[Ok[T] | Err | Clarified | Unsupported | Denied, Field(discriminator='kind')]


class TerminalCommit(DTO):
    job_id: ID
    expected_job_state: Literal['running']
    terminal: JobSnapshot
    event: TaskEvent


class CommitReceipt(DTO):
    job_id: ID
    version_id: ID | None
    run_binding_id: ID | None
    committed_seq: PositiveInt


class QuerySettings(DTO):
    timeout_ms: PositiveInt
    max_rows: Annotated[Int, Field(ge=1, le=1000)]
    max_bytes: PositiveInt
    threads: PositiveInt
    memory_mib: PositiveInt
    temp_mib: PositiveInt
    concurrency: PositiveInt
    queue_capacity: NonNegativeInt


class ImportLimits(DTO):
    bytes: PositiveInt
    rows: PositiveInt
    columns: PositiveInt


class ProviderSetting(DTO):
    provider_id: ID
    base_url: HTTPSURL
    model: ShortText
    auth: Literal['bearer']
    secret_ref: ID


class ModelSettings(DTO):
    max_attempts: PositiveInt
    max_output_tokens: PositiveInt
    timeout_seconds: PositiveInt
    providers: list[ProviderSetting]


class RuntimeSettings(DTO):
    mode: Literal['offline', 'live']
    host: ShortText
    port: Annotated[Int, Field(ge=1, le=65535)]
    data_dir: AbsolutePath
    allowed_resource_roots: list[AbsolutePath]
    query: QuerySettings
    import_limits: ImportLimits
    model: ModelSettings


class BuildSettings(DTO):
    toolchain_file: AbsolutePath
    tool_root: AbsolutePath
    run_dir: AbsolutePath
    evidence_dir: AbsolutePath
    node_heap_mib: PositiveInt
    test_workers: PositiveInt


class ProviderConfig(DTO):
    provider_id: ID
    configured: bool
    auth_present: bool
    capabilities: list[ShortText]


class PublicSettings(DTO):
    mode: Literal['offline', 'live']
    query: QuerySettings
    import_limits: ImportLimits
    providers: list[ProviderConfig]


class ErrorResponse(DTO):
    error: ErrorInfo
    request_id: ID | None


class ImportReceipt(DTO):
    source_snapshot_id: ID
    catalog_draft_id: ID
    data_revision: ID
    manifest_hash: Hash
    reused: bool


class VersionSummary(DTO):
    version_id: ID
    parent_version_id: ID | None
    created_at: Instant
    change_kind: Literal['create', 'restyle', 'switch_table']


class CursorPage(DTO):
    items: list[VersionSummary]
    next_cursor: ShortText | None


class CursorPageInput(DTO):
    limit: Annotated[Int, Field(ge=1, le=100)]
    cursor: ShortText | MISSING = MISSING


class HealthCheck(DTO):
    code: ID
    status: Literal['pass', 'fail', 'not_configured']


class HealthReport(DTO):
    status: Literal['ready', 'degraded', 'not_ready']
    mode: Literal['offline', 'live']
    checks: list[HealthCheck]


class PresentationSpec(DTO):
    display: Display
    title: Title | None
    locale: Locale


class ConnectionReceipt(DTO):
    connection_id: ID
    location_ref: ID
    source_snapshot_id: ID | None
    read_only: Literal[True]


class ImportInput(DTO):
    resource_ref: ID
    manifest_ref: ID


class CatalogPublishInput(DTO):
    draft_id: ID
    confirmation_id: ID
    base_catalog_release_id: ID | None


class SessionCreateInput(DTO):
    workspace_id: ID | None
    identity_mode: Literal['local_owner', 'synthetic']
    actor_id: ID | MISSING = MISSING


class SafeSessionReceipt(DTO):
    session_file_ref: ID
    actor_id: ID
    workspace_id: ID | None
    expires_at: Instant


class AuthorizedCatalog(CatalogRelease):
    allowed_metric_ids: list[ID]
    allowed_dimension_ids: list[ID]
    allowed_column_ids: list[ID]

    @model_validator(mode='after')
    def authorized_metric_metadata(self):
        if any(entry.metric_id not in self.allowed_metric_ids for entry in self.metrics):
            raise ValueError('hidden metric metadata is forbidden')
        return self


class AuthorizedScope(DTO):
    context: AccessContext
    action: Action
    metric_id: ID
    dependency_columns: list[ID]
    row_predicates: list[Predicate]
    fingerprint: Hash


class PlanningOutput(DTO):
    plan: GovernedPlan
    queries: list[QueryIR]
    recipes: list[QueryRecipe]


class CompilationOutput(DTO):
    bundle: ExecutionBundle
    evidence: QueryEvidence


class ExecutionOutput(DTO):
    record: ExecutionRecord
    result: ResultEnvelope


class CatalogInspectInput(DTO):
    draft_id: ID


class CatalogInspectReceipt(DTO):
    draft: CatalogDraft
    contracts: list[ContractRecord]
    diagnostics: list[ShortText]
    draft_hash: Hash


class CatalogConfirmationReceipt(DTO):
    confirmation_id: ID
    draft_id: ID
    draft_hash: Hash


class RunBindingEntry(DTO):
    widget_id: ID
    document_query_id: ID
    recipe_id: ID
    plan_id: ID
    query_id: ID
    execution_id: ID
    result_id: ID
    fact_set_id: ID
    evidence_id: ID
    pins: VersionPins
    data_revision: ID


class RunBinding(DTO):
    binding_id: ID
    workspace_id: ID
    dashboard_id: ID
    version_id: ID
    actor_id: ID
    auth_version: PositiveInt
    authorization_fingerprint: Hash
    revision: PositiveInt
    base_binding_revision: NonNegativeInt
    run_id: ID
    job_id: ID
    mode: Literal['create', 'same_snapshot', 'new_source', 'presentation_copy']
    created_at: Instant
    entries: list[RunBindingEntry]


class SameSnapshot(DTO):
    kind: Literal['same_snapshot']


class NewSource(DTO):
    kind: Literal['new_source']
    source_snapshot_id: ID
    catalog_release_id: ID


class RefreshRequest(DTO):
    base_version_id: ID
    expected_binding_revision: NonNegativeInt
    target: Annotated[SameSnapshot | NewSource, Field(discriminator='kind')]


class RefreshStatus(DTO):
    state: Literal['ready', 'never_run', 'running', 'stale', 'failed', 'denied']
    job_id: ID | None
    error: ErrorInfo | None


class DashboardReadView(DTO):
    version: DocumentVersion
    binding: RunBinding | None
    binding_revision: NonNegativeInt
    refresh: RefreshStatus
    results: list[ResultEnvelope]
    facts: list[FactSet]
    evidence: list[QueryEvidence]


class UpReceipt(DTO):
    instance_id: ID
    pid: PositiveInt
    url: ShortText
    mode: Literal['offline', 'live']
    bootstrap_file_ref: ID


class StopReceipt(DTO):
    instance_id: ID
    stopped: Literal[True]
    state_preserved: Literal[True]


class PreparedInputFile(DTO):
    ref: ID
    path: AbsolutePath
    sha256: FileHash


class ContentArtifact(DTO):
    """Metadata for the existing raw content artifact reference; bytes stored separately."""
    content_hash: Hash
    media_type: Literal['text/plain', 'application/json', 'text/csv', 'application/octet-stream']


class ArtifactHeader(DTO):
    record_id: ID
    workspace_id: ID
    content_hash: Hash


class ResourceArtifact(ArtifactHeader):
    record_type: Literal['resource_record']
    payload: ResourceRecord


class DraftArtifact(ArtifactHeader):
    record_type: Literal['catalog_draft']
    payload: CatalogDraft


class ConfirmationArtifact(ArtifactHeader):
    record_type: Literal['confirmation_record']
    payload: ConfirmationRecord


class EvidenceArtifact(ArtifactHeader):
    record_type: Literal['evidence_record']
    payload: EvidenceRecord


class ConnectionArtifact(ArtifactHeader):
    record_type: Literal['connection_record']
    payload: ConnectionRecord


class ExecutionArtifact(ArtifactHeader):
    record_type: Literal['execution_record']
    payload: ExecutionRecord


class AttemptArtifact(ArtifactHeader):
    record_type: Literal['model_attempt']
    payload: ModelAttempt


class BindingArtifact(ArtifactHeader):
    record_type: Literal['run_binding']
    payload: RunBinding


class ContentArtifactRecord(ArtifactHeader):
    record_type: Literal['content_artifact']
    payload: ContentArtifact


class RecipeArtifact(ArtifactHeader):
    record_type: Literal['query_recipe']
    payload: QueryRecipe


class ACLArtifact(ArtifactHeader):
    record_type: Literal['artifact_acl']
    payload: ArtifactACL


ArtifactRecord = Annotated[ResourceArtifact | DraftArtifact | ConfirmationArtifact | EvidenceArtifact | ConnectionArtifact | ExecutionArtifact | AttemptArtifact | BindingArtifact | ContentArtifactRecord | RecipeArtifact | ACLArtifact, Field(discriminator='record_type')]
