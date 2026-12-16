/* GENERATED from contracts/models; DO NOT EDIT. */

export type ArtifactRef = string | null;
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
export type JobId1 = string;
export type Kind = "state_changed" | "artifact_ready" | "clarification" | "error" | "heartbeat";
export type ObjectId1 = string;
export type OccurredAt = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type RequestId1 = string;
export type SchemaVersion = "openbi/task_event/v1";
export type Seq = number;
export type Stage1 =
  "accepted" | "understanding" | "planning" | "compiling" | "executing" | "binding" | "committing" | "terminal";
export type State =
  "created" | "running" | "waiting_clarification" | "completed" | "failed" | "cancelled" | "interrupted";
export type WorkspaceId1 = string;

export interface TaskEvent {
  artifact_ref: ArtifactRef;
  error: ErrorInfo | null;
  job_id: JobId1;
  kind: Kind;
  object_id: ObjectId1;
  occurred_at: OccurredAt;
  provenance: Provenance;
  request_id: RequestId1;
  schema_version: SchemaVersion;
  seq: Seq;
  stage: Stage1;
  state: State;
  workspace_id: WorkspaceId1;
}
/**
 * This interface was referenced by `TaskEvent`'s JSON-Schema
 * via the `definition` "ErrorInfo".
 */
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
/**
 * This interface was referenced by `TaskEvent`'s JSON-Schema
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
 * This interface was referenced by `TaskEvent`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
