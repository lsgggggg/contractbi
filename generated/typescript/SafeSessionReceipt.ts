/* GENERATED from contracts/models; DO NOT EDIT. */

export type ActorId = string;
export type ExpiresAt = string;
export type SessionFileRef = string;
export type WorkspaceId = string | null;

export interface SafeSessionReceipt {
  actor_id: ActorId;
  expires_at: ExpiresAt;
  session_file_ref: SessionFileRef;
  workspace_id: WorkspaceId;
}
