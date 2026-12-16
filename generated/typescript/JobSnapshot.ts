/* GENERATED from contracts/models; DO NOT EDIT. */

export type AttemptsReserved = number;
export type AttemptsUsed = number;
export type InputTokens = number | null;
export type OutputTokens = number | null;
export type UsageStatus = "known" | "unknown" | "not_called";
export type ClarificationId = string | null;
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
export type LastSeq = number;
export type Mode = "offline_scenario" | "structured" | "live";
export type ObjectId1 = string;
export type Outcome =
  | ("answered" | "clarification" | "denied" | "unsupported" | "invalid" | "timeout" | "cancelled" | "interrupted")
  | null;
export type OutputMode = "number" | "dashboard" | "both";
export type DocumentId = string | null;
export type FactSetId = string | null;
export type PlanId = string | null;
export type ResultIds = string[];
export type RunBindingId = string | null;
export type VersionId = string | null;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type RequestId1 = string;
export type SchemaVersion = "openbi/job_snapshot/v1";
export type State =
  "created" | "running" | "waiting_clarification" | "completed" | "failed" | "cancelled" | "interrupted";
export type WorkspaceId1 = string;

export interface JobSnapshot {
  budget: BudgetReceipt;
  clarification_id: ClarificationId;
  error: ErrorInfo | null;
  last_seq: LastSeq;
  mode: Mode;
  object_id: ObjectId1;
  outcome: Outcome;
  output_mode: OutputMode;
  outputs: OutputRefs;
  provenance: Provenance;
  request_id: RequestId1;
  schema_version: SchemaVersion;
  state: State;
  workspace_id: WorkspaceId1;
}
/**
 * This interface was referenced by `JobSnapshot`'s JSON-Schema
 * via the `definition` "BudgetReceipt".
 */
export interface BudgetReceipt {
  attempts_reserved: AttemptsReserved;
  attempts_used: AttemptsUsed;
  input_tokens: InputTokens;
  output_tokens: OutputTokens;
  usage_status: UsageStatus;
}
/**
 * This interface was referenced by `JobSnapshot`'s JSON-Schema
 * via the `definition` "ErrorInfo".
 */
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
/**
 * This interface was referenced by `JobSnapshot`'s JSON-Schema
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
 * This interface was referenced by `JobSnapshot`'s JSON-Schema
 * via the `definition` "OutputRefs".
 */
export interface OutputRefs {
  document_id: DocumentId;
  fact_set_id: FactSetId;
  plan_id: PlanId;
  result_ids: ResultIds;
  run_binding_id: RunBindingId;
  version_id: VersionId;
}
/**
 * This interface was referenced by `JobSnapshot`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
