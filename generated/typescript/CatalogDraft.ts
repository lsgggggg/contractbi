/* GENERATED from contracts/models; DO NOT EDIT. */

export type ContentHash = string;
export type ContractIds = string[];
export type DimensionId = string;
export type EntityDomain = string[] | null;
export type ColumnId = string;
export type TableId = string;
export type Label = string;
export type Dimensions = CatalogDimension[];
export type DraftId = string;
export type SourceSnapshotId = string;
export type State = "draft" | "confirmed" | "published";

export interface CatalogDraft {
  content_hash: ContentHash;
  contract_ids: ContractIds;
  dimensions: Dimensions;
  draft_id: DraftId;
  source_snapshot_id: SourceSnapshotId;
  state: State;
}
/**
 * This interface was referenced by `CatalogDraft`'s JSON-Schema
 * via the `definition` "CatalogDimension".
 */
export interface CatalogDimension {
  dimension_id: DimensionId;
  entity_domain: EntityDomain;
  field: FieldRef;
  label: Label;
}
/**
 * This interface was referenced by `CatalogDraft`'s JSON-Schema
 * via the `definition` "FieldRef".
 */
export interface FieldRef {
  column_id: ColumnId;
  table_id: TableId;
}
