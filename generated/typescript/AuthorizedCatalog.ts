/* GENERATED from contracts/models; DO NOT EDIT. */

export type AllowedColumnIds = string[];
export type AllowedDimensionIds = string[];
export type AllowedMetricIds = string[];
export type ApprovedBy = string | null;
export type ContentHash = string;
/**
 * @minItems 1
 */
export type ContractIds = [string, ...string[]];
export type DimensionId = string;
export type EntityDomain = string[] | null;
export type ColumnId = string;
export type TableId = string;
export type Label = string;
export type Dimensions = CatalogDimension[];
export type ContractId = string;
export type Label1 = string;
export type MetricId = string;
export type Metrics = CatalogMetric[];
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type PublishedAt = string | null;
/**
 * @maxItems 0
 */
export type Relations = [];
export type ReleaseNo = number;
export type SchemaVersion = "openbi/catalog_release/v1";
export type SourceSnapshotId = string;
export type Status = "draft" | "published" | "revoked";
export type WorkspaceId = string;

export interface AuthorizedCatalog {
  allowed_column_ids: AllowedColumnIds;
  allowed_dimension_ids: AllowedDimensionIds;
  allowed_metric_ids: AllowedMetricIds;
  approved_by: ApprovedBy;
  content_hash: ContentHash;
  contract_ids: ContractIds;
  dimensions: Dimensions;
  metrics: Metrics;
  object_id: ObjectId;
  provenance: Provenance;
  published_at: PublishedAt;
  relations: Relations;
  release_no: ReleaseNo;
  schema_version: SchemaVersion;
  source_snapshot_id: SourceSnapshotId;
  status: Status;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `AuthorizedCatalog`'s JSON-Schema
 * via the `definition` "CatalogDimension".
 */
export interface CatalogDimension {
  dimension_id: DimensionId;
  entity_domain: EntityDomain;
  field: FieldRef;
  label: Label;
}
/**
 * This interface was referenced by `AuthorizedCatalog`'s JSON-Schema
 * via the `definition` "FieldRef".
 */
export interface FieldRef {
  column_id: ColumnId;
  table_id: TableId;
}
/**
 * This interface was referenced by `AuthorizedCatalog`'s JSON-Schema
 * via the `definition` "CatalogMetric".
 */
export interface CatalogMetric {
  contract_id: ContractId;
  label: Label1;
  metric_id: MetricId;
}
/**
 * This interface was referenced by `AuthorizedCatalog`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
