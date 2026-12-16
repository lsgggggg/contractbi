/* GENERATED from contracts/models; DO NOT EDIT. */

export type ChangeKind = "create" | "restyle" | "switch_table";
export type CreatedAt = string;
export type ParentVersionId = string | null;
export type VersionId = string;
export type Items = VersionSummary[];
export type NextCursor = string | null;

export interface CursorPage {
  items: Items;
  next_cursor: NextCursor;
}
/**
 * This interface was referenced by `CursorPage`'s JSON-Schema
 * via the `definition` "VersionSummary".
 */
export interface VersionSummary {
  change_kind: ChangeKind;
  created_at: CreatedAt;
  parent_version_id: ParentVersionId;
  version_id: VersionId;
}
