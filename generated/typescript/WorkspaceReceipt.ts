/* GENERATED from contracts/models; DO NOT EDIT. */

export type Kind = "private" | "synthetic_demo";
export type OwnerActorId = string;
export type PolicyVersion = number;
export type Reused = boolean;
export type WorkspaceId = string;

export interface WorkspaceReceipt {
  kind: Kind;
  owner_actor_id: OwnerActorId;
  policy_version: PolicyVersion;
  reused: Reused;
  workspace_id: WorkspaceId;
}
