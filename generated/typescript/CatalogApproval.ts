/* GENERATED from contracts/models; DO NOT EDIT. */

export type ContractIds = string[];
export type Decision = "confirm";
export type DraftHash = string;
export type DraftId = string;
export type EvidenceIds = string[];
export type Note = string;

export interface CatalogApproval {
  contract_ids: ContractIds;
  decision: Decision;
  draft_hash: DraftHash;
  draft_id: DraftId;
  evidence_ids: EvidenceIds;
  note: Note;
}
