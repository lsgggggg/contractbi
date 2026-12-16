/* GENERATED from contracts/models; DO NOT EDIT. */

export type DocumentId = string | null;
export type FactSetId = string | null;
export type PlanId = string | null;
export type ResultIds = string[];
export type RunBindingId = string | null;
export type VersionId = string | null;

export interface OutputRefs {
  document_id: DocumentId;
  fact_set_id: FactSetId;
  plan_id: PlanId;
  result_ids: ResultIds;
  run_binding_id: RunBindingId;
  version_id: VersionId;
}
