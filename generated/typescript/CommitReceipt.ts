/* GENERATED from contracts/models; DO NOT EDIT. */

export type CommittedSeq = number;
export type JobId = string;
export type RunBindingId = string | null;
export type VersionId = string | null;

export interface CommitReceipt {
  committed_seq: CommittedSeq;
  job_id: JobId;
  run_binding_id: RunBindingId;
  version_id: VersionId;
}
