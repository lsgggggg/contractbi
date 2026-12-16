/* GENERATED from contracts/models; DO NOT EDIT. */

export type AffectedActorIds = string[];
export type PolicyReleaseId = string;
export type PolicyVersion = number;

export interface PolicyReceipt {
  affected_actor_ids: AffectedActorIds;
  policy_release_id: PolicyReleaseId;
  policy_version: PolicyVersion;
}
