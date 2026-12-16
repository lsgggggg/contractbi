/* GENERATED from contracts/models; DO NOT EDIT. */

export type Predicate = EqPredicate | InPredicate;
export type DimensionId = string;
export type Op = "eq";
export type Value = StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam;
export type Type = "string";
export type Value1 = string;
export type Type1 = "integer";
export type Value2 = number;
export type Type2 = "decimal";
export type Value3 = string;
export type Type3 = "boolean";
export type Value4 = boolean;
export type Type4 = "date";
export type Value5 = string;
export type DimensionId1 = string;
export type Op1 = "in";
/**
 * @minItems 1
 * @maxItems 100
 */
export type Values = [
  StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam,
  ...(StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam)[]
];

export interface EqPredicate {
  dimension_id: DimensionId;
  op: Op;
  value: Value;
}
export interface StringParam {
  type: Type;
  value: Value1;
}
export interface IntegerParam {
  type: Type1;
  value: Value2;
}
export interface DecimalParam {
  type: Type2;
  value: Value3;
}
export interface BooleanParam {
  type: Type3;
  value: Value4;
}
export interface DateParam {
  type: Type4;
  value: Value5;
}
export interface InPredicate {
  dimension_id: DimensionId1;
  op: Op1;
  values: Values;
}
