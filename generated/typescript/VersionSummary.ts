/* GENERATED from contracts/models; DO NOT EDIT. */

export type ChangeKind = "create" | "restyle" | "switch_table";
export type CreatedAt = string;
export type ParentVersionId = string | null;
export type VersionId = string;

export interface VersionSummary {
  change_kind: ChangeKind;
  created_at: CreatedAt;
  parent_version_id: ParentVersionId;
  version_id: VersionId;
}
