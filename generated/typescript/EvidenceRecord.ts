/* GENERATED from contracts/models; DO NOT EDIT. */

export type ContentArtifactId = string;
export type ContentHash = string;
export type EvidenceId = string;
export type Kind = "manual_confirmation" | "full_scan" | "sample" | "definition";
export type ObservedAt = string;
export type Scope = string;
export type Visibility = "admin" | "authorized_metadata";

export interface EvidenceRecord {
  content_artifact_id: ContentArtifactId;
  content_hash: ContentHash;
  evidence_id: EvidenceId;
  kind: Kind;
  observed_at: ObservedAt;
  scope: Scope;
  visibility: Visibility;
}
