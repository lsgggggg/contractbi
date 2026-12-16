/* GENERATED from contracts/models; DO NOT EDIT. */

export type ParamValue = StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam;
export type Type = "string";
export type Value = string;
export type Type1 = "integer";
export type Value1 = number;
export type Type2 = "decimal";
export type Value2 = string;
export type Type3 = "boolean";
export type Value3 = boolean;
export type Type4 = "date";
export type Value4 = string;

export interface StringParam {
  type: Type;
  value: Value;
}
export interface IntegerParam {
  type: Type1;
  value: Value1;
}
export interface DecimalParam {
  type: Type2;
  value: Value2;
}
export interface BooleanParam {
  type: Type3;
  value: Value3;
}
export interface DateParam {
  type: Type4;
  value: Value4;
}
