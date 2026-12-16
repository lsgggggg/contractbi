/* GENERATED from contracts/models; DO NOT EDIT. */

export type ActorId = string;
export type AuthVersion = number;
export type AuthorizationFingerprint = string;
export type BaseBindingRevision = number;
export type BindingId = string;
export type CreatedAt = string;
export type DashboardId = string;
export type DataRevision = string;
export type DocumentQueryId = string;
export type EvidenceId = string;
export type ExecutionId = string;
export type FactSetId = string;
export type CatalogReleaseId = string;
export type CompilerVersion = string;
export type ContractSchemaVersion = "1.0.0";
export type PolicyVersion = number;
export type RendererVersion = string;
export type SourceSnapshotId = string;
export type PlanId = string;
export type QueryId = string;
export type RecipeId = string;
export type ResultId = string;
export type WidgetId = string;
export type Entries = RunBindingEntry[];
export type JobId = string;
export type Mode = "create" | "same_snapshot" | "new_source" | "presentation_copy";
export type Revision = number;
export type RunId = string;
export type VersionId = string;
export type WorkspaceId = string;

export interface RunBinding {
  actor_id: ActorId;
  auth_version: AuthVersion;
  authorization_fingerprint: AuthorizationFingerprint;
  base_binding_revision: BaseBindingRevision;
  binding_id: BindingId;
  created_at: CreatedAt;
  dashboard_id: DashboardId;
  entries: Entries;
  job_id: JobId;
  mode: Mode;
  revision: Revision;
  run_id: RunId;
  version_id: VersionId;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `RunBinding`'s JSON-Schema
 * via the `definition` "RunBindingEntry".
 */
export interface RunBindingEntry {
  data_revision: DataRevision;
  document_query_id: DocumentQueryId;
  evidence_id: EvidenceId;
  execution_id: ExecutionId;
  fact_set_id: FactSetId;
  pins: VersionPins;
  plan_id: PlanId;
  query_id: QueryId;
  recipe_id: RecipeId;
  result_id: ResultId;
  widget_id: WidgetId;
}
/**
 * This interface was referenced by `RunBinding`'s JSON-Schema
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
