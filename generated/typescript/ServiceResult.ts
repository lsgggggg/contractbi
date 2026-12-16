/* GENERATED from contracts/models; DO NOT EDIT. */
import type { CommitReceipt } from "./CommitReceipt.js";

export type ServiceResult<T = CommitReceipt> = ServiceResultOk<T> | Err;
export type Kind = "ok";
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
export type Kind1 = "error";

export interface ServiceResultOk<T> {
  kind: Kind;
  value: T;
}
export interface Err {
  error: ErrorInfo;
  kind: Kind1;
}
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
export interface SafeContext {
  job_id?: JobId;
  object_id?: ObjectId;
  request_id?: RequestId;
  stage?: Stage;
  workspace_id?: WorkspaceId;
}
