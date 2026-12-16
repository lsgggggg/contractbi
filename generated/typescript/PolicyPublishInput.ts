/* GENERATED from contracts/models; DO NOT EDIT. */

export type BasePolicyVersion = number;
export type ContentHash = string;
export type Default = "deny";
export type Actions = ("read" | "query" | "edit" | "admin")[];
export type ActorId = string;
export type ColumnIds = string[];
export type MetricIds = string[];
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
export type RowFilters = (EqPredicate | InPredicate)[];
export type Denies = PolicyEntry[];
export type Grants = PolicyEntry[];
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type SchemaVersion = "openbi/policy_release/v1";
export type SyntheticOnly = boolean;
export type Version = number;
export type WorkspaceId = string;

export interface PolicyPublishInput {
  base_policy_version: BasePolicyVersion;
  policy: PolicyRelease;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "PolicyRelease".
 */
export interface PolicyRelease {
  content_hash: ContentHash;
  default: Default;
  denies: Denies;
  grants: Grants;
  object_id: ObjectId;
  provenance: Provenance;
  schema_version: SchemaVersion;
  synthetic_only: SyntheticOnly;
  version: Version;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "PolicyEntry".
 */
export interface PolicyEntry {
  actions: Actions;
  actor_id: ActorId;
  column_ids: ColumnIds;
  metric_ids: MetricIds;
  row_filters: RowFilters;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "EqPredicate".
 */
export interface EqPredicate {
  dimension_id: DimensionId;
  op: Op;
  value: Value;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "StringParam".
 */
export interface StringParam {
  type: Type;
  value: Value1;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "IntegerParam".
 */
export interface IntegerParam {
  type: Type1;
  value: Value2;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "DecimalParam".
 */
export interface DecimalParam {
  type: Type2;
  value: Value3;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "BooleanParam".
 */
export interface BooleanParam {
  type: Type3;
  value: Value4;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "DateParam".
 */
export interface DateParam {
  type: Type4;
  value: Value5;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "InPredicate".
 */
export interface InPredicate {
  dimension_id: DimensionId1;
  op: Op1;
  values: Values;
}
/**
 * This interface was referenced by `PolicyPublishInput`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
