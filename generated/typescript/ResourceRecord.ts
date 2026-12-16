/* GENERATED from contracts/models; DO NOT EDIT. */

export type CanonicalPath = string;
export type ContentHash = string;
export type DeviceId = string;
export type FileId = string;
export type Kind = "csv" | "manifest" | "duckdb";
export type ReadOnly = true;
export type RegisteredAt = string;
export type RegisteredBy = string;
export type ResourceId = string;
export type WorkspaceId = string;

export interface ResourceRecord {
  canonical_path: CanonicalPath;
  content_hash: ContentHash;
  device_id: DeviceId;
  file_id: FileId;
  kind: Kind;
  read_only: ReadOnly;
  registered_at: RegisteredAt;
  registered_by: RegisteredBy;
  resource_id: ResourceId;
  workspace_id: WorkspaceId;
}
