/* GENERATED from contracts/models; DO NOT EDIT. */

export type AuthorizationFingerprint = string | null;
export type OwnerActorId = string;
export type Readers = string[];
export type RequiredColumnIds = string[];
export type RequiredMetricIds = string[];
export type WorkspaceId = string;

export interface ArtifactACL {
  authorization_fingerprint: AuthorizationFingerprint;
  owner_actor_id: OwnerActorId;
  readers: Readers;
  required_column_ids: RequiredColumnIds;
  required_metric_ids: RequiredMetricIds;
  workspace_id: WorkspaceId;
}
