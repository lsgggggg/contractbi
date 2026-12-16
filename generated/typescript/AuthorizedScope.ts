/* GENERATED from contracts/models; DO NOT EDIT. */

export type Action = "read" | "query" | "edit" | "admin";
export type ActorId = string;
export type Name = string;
export type Value = string;
export type Attributes = Attribute[];
export type AuthVersion = number;
export type Groups = string[];
export type IdentityMode = "local_owner" | "synthetic";
export type ObjectId = string;
export type PermissionFingerprint = string;
export type PolicyVersion = number;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type SchemaVersion = "openbi/access_context/v1";
export type WorkspaceId = string;
export type DependencyColumns = string[];
export type Fingerprint = string;
export type MetricId = string;
export type DimensionId = string;
export type Op = "eq";
export type Value1 = StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam;
export type Type = "string";
export type Value2 = string;
export type Type1 = "integer";
export type Value3 = number;
export type Type2 = "decimal";
export type Value4 = string;
export type Type3 = "boolean";
export type Value5 = boolean;
export type Type4 = "date";
export type Value6 = string;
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
export type RowPredicates = (EqPredicate | InPredicate)[];

export interface AuthorizedScope {
  action: Action;
  context: AccessContext;
  dependency_columns: DependencyColumns;
  fingerprint: Fingerprint;
  metric_id: MetricId;
  row_predicates: RowPredicates;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "AccessContext".
 */
export interface AccessContext {
  actor_id: ActorId;
  attributes: Attributes;
  auth_version: AuthVersion;
  groups: Groups;
  identity_mode: IdentityMode;
  object_id: ObjectId;
  permission_fingerprint: PermissionFingerprint;
  policy_version: PolicyVersion;
  provenance: Provenance;
  schema_version: SchemaVersion;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "Attribute".
 */
export interface Attribute {
  name: Name;
  value: Value;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "EqPredicate".
 */
export interface EqPredicate {
  dimension_id: DimensionId;
  op: Op;
  value: Value1;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "StringParam".
 */
export interface StringParam {
  type: Type;
  value: Value2;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "IntegerParam".
 */
export interface IntegerParam {
  type: Type1;
  value: Value3;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "DecimalParam".
 */
export interface DecimalParam {
  type: Type2;
  value: Value4;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "BooleanParam".
 */
export interface BooleanParam {
  type: Type3;
  value: Value5;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "DateParam".
 */
export interface DateParam {
  type: Type4;
  value: Value6;
}
/**
 * This interface was referenced by `AuthorizedScope`'s JSON-Schema
 * via the `definition` "InPredicate".
 */
export interface InPredicate {
  dimension_id: DimensionId1;
  op: Op1;
  values: Values;
}
