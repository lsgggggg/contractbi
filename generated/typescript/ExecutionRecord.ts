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
 * This interface was referenced by `ExecutionRecord`'s JSON-Schema
 * via the `definition` "ErrorInfo".
 */
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
/**
 * This interface was referenced by `ExecutionRecord`'s JSON-Schema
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
 * This interface was referenced by `ExecutionRecord`'s JSON-Schema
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
