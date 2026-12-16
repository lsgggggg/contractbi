/* GENERATED from contracts/models; DO NOT EDIT. */

export type AuthorizationFingerprint = string;
export type DataRevision = string;
export type EndedAt = string | null;
export type Code =
  | "invalid_contract"
  | "unsupported_schema_version"
  | "unsupported_operator"
  | "unsupported_query_shape"
  | "unsupported_display"
  | "clarification_required"
  | "access_denied"
  | "stale_source"
  | "stale_catalog"
  | "stale_authorization"
  | "illegal_aggregation"
  | "unsafe_sql"
  | "invalid_bindings"
  | "model_unavailable"
  | "invalid_model_output"
  | "model_timeout"
  | "query_timeout"
  | "resource_limit"
  | "source_unavailable"
  | "version_conflict"
  | "run_binding_conflict"
  | "idempotency_conflict"
  | "storage_unavailable"
  | "interrupted"
  | "import_rejected"
  | "unsupported_profile"
  | "unsupported_policy"
  | "missing_prerequisite"
  | "disk_pressure"
  | "unsafe_data_dir"
  | "port_in_use"
  | "init_failed"
  | "not_ready"
  | "config_drift"
  | "config_conflict"
  | "schema_drift";
export type MessageKey = string;
export type Retryable = boolean;
export type JobId = string;
export type ObjectId = string;
export type RequestId = string;
export type Stage = string;
export type WorkspaceId = string;
export type ExecutionId = string;
export type JobId1 = string;
export type MaterializedRows = number;
export type ObservedBytes = number;
export type ObservedRows = number;
export type CatalogReleaseId = string;
export type CompilerVersion = string;
export type ContractSchemaVersion = "1.0.0";
export type PolicyVersion = number;
export type RendererVersion = string;
export type SourceSnapshotId = string;
export type PlanId = string;
export type QueryId = string;
export type ResultId = string | null;
export type StartedAt = string;
export type State = "running" | "completed" | "failed" | "cancelled";
export type AsOf = string;
export type AuthorizationFingerprint1 = string;
export type FieldId = string;
export type RowIndex = number;
export type Status = "complete" | "missing" | "incomplete";
export type CellQuality = CellQuality1[];
/**
 * @minItems 1
 */
export type Columns = [ColumnSpec, ...ColumnSpec[]];
export type FieldId1 = string;
export type Label = string;
export type LogicalType = "string" | "integer" | "decimal" | "boolean" | "date" | "datetime";
export type Nullable = boolean;
export type Unit = string | null;
export type ExpectedEntities = number | null;
export type MissingCells = number;
export type ObservedEntities = number | null;
export type ReasonCode = string | null;
export type Status1 = "complete" | "empty" | "incomplete" | "truncated" | "coverage_unknown";
export type DataRevision1 = string;
export type ExecutionId1 = string;
export type ObjectId1 = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type QueryId1 = string;
export type RowCount = number;
/**
 * @maxItems 1000
 */
export type Rows = (string | number | boolean | null)[][];
export type SchemaVersion = "openbi/result_envelope/v1";
export type WorkspaceId1 = string;

export interface ExecutionOutput {
  record: ExecutionRecord;
  result: ResultEnvelope;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "ExecutionRecord".
 */
export interface ExecutionRecord {
  authorization_fingerprint: AuthorizationFingerprint;
  data_revision: DataRevision;
  ended_at: EndedAt;
  error: ErrorInfo | null;
  execution_id: ExecutionId;
  job_id: JobId1;
  materialized_rows: MaterializedRows;
  observed_bytes: ObservedBytes;
  observed_rows: ObservedRows;
  pins: VersionPins;
  plan_id: PlanId;
  query_id: QueryId;
  result_id: ResultId;
  started_at: StartedAt;
  state: State;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "ErrorInfo".
 */
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "SafeContext".
 */
export interface SafeContext {
  job_id?: JobId;
  object_id?: ObjectId;
  request_id?: RequestId;
  stage?: Stage;
  workspace_id?: WorkspaceId;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "VersionPins".
 */
export interface VersionPins {
  catalog_release_id: CatalogReleaseId;
  compiler_version: CompilerVersion;
  contract_schema_version: ContractSchemaVersion;
  policy_version: PolicyVersion;
  renderer_version: RendererVersion;
  source_snapshot_id: SourceSnapshotId;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "ResultEnvelope".
 */
export interface ResultEnvelope {
  as_of: AsOf;
  authorization_fingerprint: AuthorizationFingerprint1;
  cell_quality: CellQuality;
  columns: Columns;
  completeness: Completeness;
  data_revision: DataRevision1;
  execution_id: ExecutionId1;
  object_id: ObjectId1;
  pins: VersionPins;
  provenance: Provenance;
  query_id: QueryId1;
  row_count: RowCount;
  rows: Rows;
  schema_version: SchemaVersion;
  workspace_id: WorkspaceId1;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "CellQuality".
 */
export interface CellQuality1 {
  field_id: FieldId;
  row_index: RowIndex;
  status: Status;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "ColumnSpec".
 */
export interface ColumnSpec {
  field_id: FieldId1;
  label: Label;
  logical_type: LogicalType;
  nullable: Nullable;
  unit: Unit;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "Completeness".
 */
export interface Completeness {
  expected_entities: ExpectedEntities;
  missing_cells: MissingCells;
  observed_entities: ObservedEntities;
  reason_code: ReasonCode;
  status: Status1;
}
/**
 * This interface was referenced by `ExecutionOutput`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
