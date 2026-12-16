/* GENERATED from contracts/models; DO NOT EDIT. */

export type AsOf = string;
export type AuthorizationFingerprint = string;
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
export type DataRevision = string;
export type ExecutionId = string;
export type ObjectId = string;
export type CatalogReleaseId = string;
export type CompilerVersion = string;
export type ContractSchemaVersion = "1.0.0";
export type PolicyVersion = number;
export type RendererVersion = string;
export type SourceSnapshotId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type QueryId = string;
export type RowCount = number;
/**
 * @maxItems 1000
 */
export type Rows = (string | number | boolean | null)[][];
export type SchemaVersion = "openbi/result_envelope/v1";
export type WorkspaceId = string;

export interface ResultEnvelope {
  as_of: AsOf;
  authorization_fingerprint: AuthorizationFingerprint;
  cell_quality: CellQuality;
  columns: Columns;
  completeness: Completeness;
  data_revision: DataRevision;
  execution_id: ExecutionId;
  object_id: ObjectId;
  pins: VersionPins;
  provenance: Provenance;
  query_id: QueryId;
  row_count: RowCount;
  rows: Rows;
  schema_version: SchemaVersion;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `ResultEnvelope`'s JSON-Schema
 * via the `definition` "CellQuality".
 */
export interface CellQuality1 {
  field_id: FieldId;
  row_index: RowIndex;
  status: Status;
}
/**
 * This interface was referenced by `ResultEnvelope`'s JSON-Schema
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
 * This interface was referenced by `ResultEnvelope`'s JSON-Schema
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
 * This interface was referenced by `ResultEnvelope`'s JSON-Schema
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
 * This interface was referenced by `ResultEnvelope`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
