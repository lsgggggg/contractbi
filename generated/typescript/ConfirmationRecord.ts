/* GENERATED from contracts/models; DO NOT EDIT. */

export type ContractIds = string[];
export type Decision = "confirm";
export type DraftHash = string;
export type DraftId = string;
export type EvidenceIds = string[];
export type Note = string;
export type ApprovedAt = string;
export type ApprovedBy = string;

export interface ConfirmationRecord {
  approval: CatalogApproval;
  approved_at: ApprovedAt;
  approved_by: ApprovedBy;
}
/**
 * This interface was referenced by `ConfirmationRecord`'s JSON-Schema
 * via the `definition` "CatalogApproval".
 */
export interface CatalogApproval {
  contract_ids: ContractIds;
  decision: Decision;
  draft_hash: DraftHash;
  draft_id: DraftId;
  evidence_ids: EvidenceIds;
  note: Note;
}
