/* GENERATED from contracts/models; DO NOT EDIT. */

export type ContentHash = string;
export type Kind = "csv" | "manifest" | "duckdb";
export type ResourceId = string;
export type WorkspaceId = string;

export interface PublicResource {
  content_hash: ContentHash;
  kind: Kind;
  resource_id: ResourceId;
  workspace_id: WorkspaceId;
}
