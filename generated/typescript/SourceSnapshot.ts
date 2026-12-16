/* GENERATED from contracts/models; DO NOT EDIT. */

export type CapturedAt = string;
export type ConnectionId = string;
export type ContentHash = string;
export type DataRevision = string;
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type SchemaVersion = "openbi/source_snapshot/v1";
export type ColumnId = string;
export type LogicalType = "string" | "integer" | "decimal" | "boolean" | "date" | "datetime";
export type Nullable = boolean;
export type PhysicalName = string;
export type Columns = PhysicalColumn[];
export type PhysicalName1 = string;
export type PhysicalSchema = string;
export type PrimaryKey = string[];
export type RowCount = number | null;
export type TableId = string;
export type Uniqueness = "verified_full" | "unknown";
export type Tables = PhysicalTable[];
export type WorkspaceId = string;

export interface SourceSnapshot {
  captured_at: CapturedAt;
  connection_id: ConnectionId;
  content_hash: ContentHash;
  data_revision: DataRevision;
  object_id: ObjectId;
  provenance: Provenance;
  schema_version: SchemaVersion;
  tables: Tables;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `SourceSnapshot`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
/**
 * This interface was referenced by `SourceSnapshot`'s JSON-Schema
 * via the `definition` "PhysicalTable".
 */
export interface PhysicalTable {
  columns: Columns;
  physical_name: PhysicalName1;
  physical_schema: PhysicalSchema;
  primary_key: PrimaryKey;
  row_count: RowCount;
  table_id: TableId;
  uniqueness: Uniqueness;
}
/**
 * This interface was referenced by `SourceSnapshot`'s JSON-Schema
 * via the `definition` "PhysicalColumn".
 */
export interface PhysicalColumn {
  column_id: ColumnId;
  logical_type: LogicalType;
  nullable: Nullable;
  physical_name: PhysicalName;
}
