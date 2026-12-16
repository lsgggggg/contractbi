/* GENERATED from contracts/models; DO NOT EDIT. */

export type ExpectedEntities = number | null;
export type MissingCells = number;
export type ObservedEntities = number | null;
export type ReasonCode = string | null;
export type Status = "complete" | "empty" | "incomplete" | "truncated" | "coverage_unknown";
export type FactId = string;
export type FieldId = string;
export type Kind = "scalar" | "cell";
export type RowIndex = number;
export type Unit = string | null;
export type Value = string | number | boolean | null;
export type Facts = Fact[];
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type ResultId = string;
export type SchemaVersion = "openbi/fact_set/v1";
export type WorkspaceId = string;

export interface FactSet {
  completeness: Completeness;
  facts: Facts;
  object_id: ObjectId;
  provenance: Provenance;
  result_id: ResultId;
  schema_version: SchemaVersion;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `FactSet`'s JSON-Schema
 * via the `definition` "Completeness".
 */
export interface Completeness {
  expected_entities: ExpectedEntities;
  missing_cells: MissingCells;
  observed_entities: ObservedEntities;
  reason_code: ReasonCode;
  status: Status;
}
/**
 * This interface was referenced by `FactSet`'s JSON-Schema
 * via the `definition` "Fact".
 */
export interface Fact {
  fact_id: FactId;
  field_id: FieldId;
  kind: Kind;
  row_index: RowIndex;
  unit: Unit;
  value: Value;
}
/**
 * This interface was referenced by `FactSet`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
