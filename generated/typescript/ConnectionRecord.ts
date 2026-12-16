/* GENERATED from contracts/models; DO NOT EDIT. */

export type Egress = "metadata_only" | "none";
export type Kind = "duckdb" | "csv_import";
export type LocationRef = string;
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type ReadOnly = true;
export type SampleLimit = number;
export type SchemaVersion = "openbi/connection_spec/v1";
/**
 * @minItems 1
 */
export type Scope = [ScopeEntry, ...ScopeEntry[]];
/**
 * @minItems 1
 */
export type ColumnIds = [string, ...string[]];
export type TableId = string;
export type SecretRef = string;
export type WorkspaceId = string;
export type ContentHash = string;
export type ResourceId = string;

export interface ConnectionRecord {
  connection: ConnectionSpec;
  content_hash: ContentHash;
  resource_id: ResourceId;
}
/**
 * This interface was referenced by `ConnectionRecord`'s JSON-Schema
 * via the `definition` "ConnectionSpec".
 */
export interface ConnectionSpec {
  egress: Egress;
  kind: Kind;
  location_ref: LocationRef;
  object_id: ObjectId;
  provenance: Provenance;
  read_only: ReadOnly;
  sample_limit: SampleLimit;
  schema_version: SchemaVersion;
  scope: Scope;
  secret_ref?: SecretRef;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `ConnectionRecord`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
/**
 * This interface was referenced by `ConnectionRecord`'s JSON-Schema
 * via the `definition` "ScopeEntry".
 */
export interface ScopeEntry {
  column_ids: ColumnIds;
  table_id: TableId;
}
