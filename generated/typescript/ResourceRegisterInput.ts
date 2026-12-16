/* GENERATED from contracts/models; DO NOT EDIT. */

export type AbsolutePath = string;
export type ExpectedFileHash = string;
export type Kind = "csv" | "manifest" | "duckdb";
export type ResourceId = string;
export type WorkspaceId = string;

export interface ResourceRegisterInput {
  absolute_path: AbsolutePath;
  expected_file_hash: ExpectedFileHash;
  kind: Kind;
  resource_id: ResourceId;
  workspace_id: WorkspaceId;
}
