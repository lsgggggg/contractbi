/* GENERATED from contracts/models; DO NOT EDIT. */

export type Kind = "private" | "synthetic_demo";
export type Label = string;
export type WorkspaceId = string;

export interface WorkspaceCreateInput {
  kind: Kind;
  label: Label;
  workspace_id: WorkspaceId;
}
