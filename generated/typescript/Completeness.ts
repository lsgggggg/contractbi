/* GENERATED from contracts/models; DO NOT EDIT. */

export type ExpectedEntities = number | null;
export type MissingCells = number;
export type ObservedEntities = number | null;
export type ReasonCode = string | null;
export type Status = "complete" | "empty" | "incomplete" | "truncated" | "coverage_unknown";

export interface Completeness {
  expected_entities: ExpectedEntities;
  missing_cells: MissingCells;
  observed_entities: ObservedEntities;
  reason_code: ReasonCode;
  status: Status;
}
