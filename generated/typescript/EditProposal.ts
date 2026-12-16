/* GENERATED from contracts/models; DO NOT EDIT. */

export type Action = Restyle | SwitchTable;
export type ColorToken = "ink" | "slate" | "blue";
export type Display = "table" | "bar" | "line";
export type Kind = "restyle";
export type ShowLabels = boolean;
export type Title = string;
export type Kind1 = "switch_table";
export type BaseVersionId = string;
export type DashboardId = string;
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type SchemaVersion = "openbi/edit_proposal/v1";
export type TargetWidgetId = string;
export type WorkspaceId = string;

export interface EditProposal {
  action: Action;
  base_version_id: BaseVersionId;
  dashboard_id: DashboardId;
  object_id: ObjectId;
  provenance: Provenance;
  schema_version: SchemaVersion;
  target_widget_id: TargetWidgetId;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `EditProposal`'s JSON-Schema
 * via the `definition` "Restyle".
 */
export interface Restyle {
  color_token?: ColorToken;
  display?: Display;
  kind: Kind;
  show_labels?: ShowLabels;
  title?: Title;
}
/**
 * This interface was referenced by `EditProposal`'s JSON-Schema
 * via the `definition` "SwitchTable".
 */
export interface SwitchTable {
  kind: Kind1;
}
/**
 * This interface was referenced by `EditProposal`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
