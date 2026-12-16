/* GENERATED from contracts/models; DO NOT EDIT. */

export type ActorId = string;
export type AuthVersion = number;
export type CsrfToken = string;
export type ExpiresAt = string;
export type IdentityMode = "local_owner" | "synthetic";
export type WorkspaceId = string | null;

export interface SessionView {
  actor_id: ActorId;
  auth_version: AuthVersion;
  csrf_token: CsrfToken;
  expires_at: ExpiresAt;
  identity_mode: IdentityMode;
  workspace_id: WorkspaceId;
}
