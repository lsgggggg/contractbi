/* GENERATED from contracts/models; DO NOT EDIT. */

export type BaseVersionId = string;
export type ExpectedBindingRevision = number;
export type Target = SameSnapshot | NewSource;
export type Kind = "same_snapshot";
export type CatalogReleaseId = string;
export type Kind1 = "new_source";
export type SourceSnapshotId = string;

export interface RefreshRequest {
  base_version_id: BaseVersionId;
  expected_binding_revision: ExpectedBindingRevision;
  target: Target;
}
/**
 * This interface was referenced by `RefreshRequest`'s JSON-Schema
 * via the `definition` "SameSnapshot".
 */
export interface SameSnapshot {
  kind: Kind;
}
/**
 * This interface was referenced by `RefreshRequest`'s JSON-Schema
 * via the `definition` "NewSource".
 */
export interface NewSource {
  catalog_release_id: CatalogReleaseId;
  kind: Kind1;
  source_snapshot_id: SourceSnapshotId;
}
