/* GENERATED from contracts/models; DO NOT EDIT. */

export type Active = boolean;
export type CatalogReleaseId = string;
export type DraftId = string;
export type PolicyVersion = number;
export type SourceSnapshotId = string;

export interface PublishReceipt {
  active: Active;
  catalog_release_id: CatalogReleaseId;
  draft_id: DraftId;
  policy_version: PolicyVersion;
  source_snapshot_id: SourceSnapshotId;
}
