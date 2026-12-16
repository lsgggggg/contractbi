/* GENERATED from contracts/models; DO NOT EDIT. */

export type ColumnId = string;
export type LogicalType = "string" | "integer" | "decimal" | "boolean" | "date" | "datetime";
export type Nullable = boolean;
export type PhysicalName = string;
export type TableId = string;
export type Unit = string | null;

export interface SamplePackColumn {
  column_id: ColumnId;
  logical_type: LogicalType;
  nullable: Nullable;
  physical_name: PhysicalName;
  table_id: TableId;
  unit: Unit;
}
