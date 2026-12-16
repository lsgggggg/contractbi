/* GENERATED from contracts/models; DO NOT EDIT. */

export type AttemptId = string;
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
export type InputTokens = number | null;
export type JobId1 = string;
export type Ordinal = number;
export type Outcome = "reserved" | "succeeded" | "failed" | "timeout" | "cancelled";
export type OutputTokens = number | null;
export type ProviderId = string;
export type Purpose = "initial" | "repair";
export type RequestHash = string;
export type StartedAt = string;
export type UsageStatus = "known" | "unknown" | "not_called";

export interface ModelAttempt {
  attempt_id: AttemptId;
  ended_at: EndedAt;
  error: ErrorInfo | null;
  input_tokens: InputTokens;
  job_id: JobId1;
  ordinal: Ordinal;
  outcome: Outcome;
  output_tokens: OutputTokens;
  provider_id: ProviderId;
  purpose: Purpose;
  request_hash: RequestHash;
  started_at: StartedAt;
  usage_status: UsageStatus;
}
/**
 * This interface was referenced by `ModelAttempt`'s JSON-Schema
 * via the `definition` "ErrorInfo".
 */
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
/**
 * This interface was referenced by `ModelAttempt`'s JSON-Schema
 * via the `definition` "SafeContext".
 */
export interface SafeContext {
  job_id?: JobId;
  object_id?: ObjectId;
  request_id?: RequestId;
  stage?: Stage;
  workspace_id?: WorkspaceId;
}
