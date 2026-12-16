/* GENERATED from contracts/models; DO NOT EDIT. */

export type ActorId = string;
export type IdentityMode = "local_owner" | "synthetic";
export type WorkspaceId = string | null;

export interface SessionCreateInput {
  actor_id?: ActorId;
  identity_mode: IdentityMode;
  workspace_id: WorkspaceId;
}
