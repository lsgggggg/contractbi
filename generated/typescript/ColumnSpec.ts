/* GENERATED from contracts/models; DO NOT EDIT. */

export type FieldId = string;
export type Label = string;
export type LogicalType = "string" | "integer" | "decimal" | "boolean" | "date" | "datetime";
export type Nullable = boolean;
export type Unit = string | null;

export interface ColumnSpec {
  field_id: FieldId;
  label: Label;
  logical_type: LogicalType;
  nullable: Nullable;
  unit: Unit;
}
