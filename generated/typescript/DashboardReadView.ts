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
export type BindingRevision = number;
export type AstHash = string;
export type ContractIds = string[];
export type Dialect = "duckdb";
export type ExplanationCodes = string[];
export type MetricIds = string[];
export type ObjectId = string;
export type ParameterNames = string[];
export type PlanId1 = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type QueryId1 = string;
export type Redacted = true;
export type SchemaVersion = "openbi/query_evidence/v1";
export type SqlTemplate = string | null;
export type WorkspaceId1 = string;
export type Evidence = QueryEvidence[];
export type ExpectedEntities = number | null;
export type MissingCells = number;
export type ObservedEntities = number | null;
export type ReasonCode = string | null;
export type Status = "complete" | "empty" | "incomplete" | "truncated" | "coverage_unknown";
export type FactId = string;
export type FieldId = string;
export type Kind = "scalar" | "cell";
export type RowIndex = number;
export type Unit = string | null;
export type Value = string | number | boolean | null;
export type Facts1 = Fact[];
export type ObjectId1 = string;
export type ResultId1 = string;
export type SchemaVersion1 = "openbi/fact_set/v1";
export type WorkspaceId2 = string;
export type Facts = FactSet[];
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
export type JobId1 = string;
export type ObjectId2 = string;
export type RequestId = string;
export type Stage = string;
export type WorkspaceId3 = string;
export type JobId2 = string | null;
export type State = "ready" | "never_run" | "running" | "stale" | "failed" | "denied";
export type AsOf = string;
export type AuthorizationFingerprint1 = string;
export type FieldId1 = string;
export type RowIndex1 = number;
export type Status1 = "complete" | "missing" | "incomplete";
export type CellQuality = CellQuality1[];
/**
 * @minItems 1
 */
export type Columns = [ColumnSpec, ...ColumnSpec[]];
export type FieldId2 = string;
export type Label = string;
export type LogicalType = "string" | "integer" | "decimal" | "boolean" | "date" | "datetime";
export type Nullable = boolean;
export type Unit1 = string | null;
export type DataRevision1 = string;
export type ExecutionId1 = string;
export type ObjectId3 = string;
export type QueryId2 = string;
export type RowCount = number;
/**
 * @maxItems 1000
 */
export type Rows = (string | number | boolean | null)[][];
export type SchemaVersion2 = "openbi/result_envelope/v1";
export type WorkspaceId4 = string;
export type Results = ResultEnvelope[];
export type BaseVersionId = string | null;
export type ChangeKind = "create" | "restyle" | "switch_table";
export type ContentHash = string;
export type CreatedAt1 = string;
export type CreatedBy = string;
export type DashboardId1 = string;
export type CatalogReleaseId1 = string;
export type Locale = "zh-CN" | "en";
export type ObjectId4 = string;
/**
 * @minItems 1
 */
export type QueryIds = [string, ...string[]];
export type RendererVersion1 = string;
export type SchemaVersion3 = "openbi/dashboard_document/v1";
export type Title = string;
/**
 * @minItems 1
 * @maxItems 4
 */
export type Widgets = [Widget] | [Widget, Widget] | [Widget, Widget, Widget] | [Widget, Widget, Widget, Widget];
export type FieldId3 = string;
export type Role = "x" | "y" | "value" | "detail";
export type Bindings = Binding[];
export type H = number;
export type W = number;
export type X = number;
export type Y = number;
export type QueryId3 = string;
export type ColorToken = "ink" | "slate" | "blue";
export type ShowLabels = boolean;
export type Title1 = string;
export type Type = "number" | "table" | "bar" | "line";
export type WidgetId1 = string;
export type WorkspaceId5 = string;
export type ObjectId5 = string;
export type ParentVersionId = string | null;
/**
 * @minItems 1
 */
export type RecipePlanIds = [string, ...string[]];
export type SchemaVersion4 = "openbi/document_version/v1";
export type WorkspaceId6 = string;

export interface DashboardReadView {
  binding: RunBinding | null;
  binding_revision: BindingRevision;
  evidence: Evidence;
  facts: Facts;
  refresh: RefreshStatus;
  results: Results;
  version: DocumentVersion;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "RunBinding".
 */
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
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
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
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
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
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "QueryEvidence".
 */
export interface QueryEvidence {
  ast_hash: AstHash;
  contract_ids: ContractIds;
  dialect: Dialect;
  explanation_codes: ExplanationCodes;
  metric_ids: MetricIds;
  object_id: ObjectId;
  parameter_names: ParameterNames;
  pins: VersionPins;
  plan_id: PlanId1;
  provenance: Provenance;
  query_id: QueryId1;
  redacted: Redacted;
  schema_version: SchemaVersion;
  sql_template: SqlTemplate;
  workspace_id: WorkspaceId1;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "FactSet".
 */
export interface FactSet {
  completeness: Completeness;
  facts: Facts1;
  object_id: ObjectId1;
  provenance: Provenance;
  result_id: ResultId1;
  schema_version: SchemaVersion1;
  workspace_id: WorkspaceId2;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "Completeness".
 */
export interface Completeness {
  expected_entities: ExpectedEntities;
  missing_cells: MissingCells;
  observed_entities: ObservedEntities;
  reason_code: ReasonCode;
  status: Status;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "Fact".
 */
export interface Fact {
  fact_id: FactId;
  field_id: FieldId;
  kind: Kind;
  row_index: RowIndex;
  unit: Unit;
  value: Value;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "RefreshStatus".
 */
export interface RefreshStatus {
  error: ErrorInfo | null;
  job_id: JobId2;
  state: State;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "ErrorInfo".
 */
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "SafeContext".
 */
export interface SafeContext {
  job_id?: JobId1;
  object_id?: ObjectId2;
  request_id?: RequestId;
  stage?: Stage;
  workspace_id?: WorkspaceId3;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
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
  object_id: ObjectId3;
  pins: VersionPins;
  provenance: Provenance;
  query_id: QueryId2;
  row_count: RowCount;
  rows: Rows;
  schema_version: SchemaVersion2;
  workspace_id: WorkspaceId4;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "CellQuality".
 */
export interface CellQuality1 {
  field_id: FieldId1;
  row_index: RowIndex1;
  status: Status1;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "ColumnSpec".
 */
export interface ColumnSpec {
  field_id: FieldId2;
  label: Label;
  logical_type: LogicalType;
  nullable: Nullable;
  unit: Unit1;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "DocumentVersion".
 */
export interface DocumentVersion {
  base_version_id: BaseVersionId;
  change_kind: ChangeKind;
  content_hash: ContentHash;
  created_at: CreatedAt1;
  created_by: CreatedBy;
  dashboard_id: DashboardId1;
  document_snapshot: DashboardDocument;
  object_id: ObjectId5;
  parent_version_id: ParentVersionId;
  provenance: Provenance;
  recipe_plan_ids: RecipePlanIds;
  schema_version: SchemaVersion4;
  workspace_id: WorkspaceId6;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "DashboardDocument".
 */
export interface DashboardDocument {
  catalog_release_id: CatalogReleaseId1;
  locale: Locale;
  object_id: ObjectId4;
  provenance: Provenance;
  query_ids: QueryIds;
  renderer_version: RendererVersion1;
  schema_version: SchemaVersion3;
  title: Title;
  widgets: Widgets;
  workspace_id: WorkspaceId5;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "Widget".
 */
export interface Widget {
  bindings: Bindings;
  grid: Grid;
  query_id: QueryId3;
  style: Style;
  title: Title1;
  type: Type;
  widget_id: WidgetId1;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "Binding".
 */
export interface Binding {
  field_id: FieldId3;
  role: Role;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "Grid".
 */
export interface Grid {
  h: H;
  w: W;
  x: X;
  y: Y;
}
/**
 * This interface was referenced by `DashboardReadView`'s JSON-Schema
 * via the `definition` "Style".
 */
export interface Style {
  color_token: ColorToken;
  show_labels: ShowLabels;
}
