/* GENERATED from contracts/models; DO NOT EDIT. */

export type CatalogDraftId = string;
export type DataRevision = string;
export type ManifestHash = string;
export type Reused = boolean;
export type SourceSnapshotId = string;

export interface ImportReceipt {
  catalog_draft_id: CatalogDraftId;
  data_revision: DataRevision;
  manifest_hash: ManifestHash;
  reused: Reused;
  source_snapshot_id: SourceSnapshotId;
}
