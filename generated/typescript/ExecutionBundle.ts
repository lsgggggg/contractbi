/* GENERATED from contracts/models; DO NOT EDIT. */

export type AstHash = string;
export type AuthorizationFingerprint = string;
export type ConnectionId = string;
export type Dialect = "duckdb";
export type MaxBytes = number;
export type MaxRows = number;
export type ObjectId = string;
export type Name = string;
export type Origin = "user" | "policy" | "system";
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
export type Parameters = BoundParameter[];
export type CatalogReleaseId = string;
export type CompilerVersion = string;
export type ContractSchemaVersion = "1.0.0";
export type PolicyVersion = number;
export type RendererVersion = string;
export type SourceSnapshotId = string;
export type PlanId = string;
export type ProbeMaxRows = number;
export type Origin1 = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type QueryId = string;
export type SchemaVersion = "openbi/execution_bundle/v1";
export type SqlTemplate = string;
export type TimeoutMs = number;
export type WorkspaceId = string;

export interface ExecutionBundle {
  ast_hash: AstHash;
  authorization_fingerprint: AuthorizationFingerprint;
  connection_id: ConnectionId;
  dialect: Dialect;
  max_bytes: MaxBytes;
  max_rows: MaxRows;
  object_id: ObjectId;
  parameters: Parameters;
  pins: VersionPins;
  plan_id: PlanId;
  probe_max_rows: ProbeMaxRows;
  provenance: Provenance;
  query_id: QueryId;
  schema_version: SchemaVersion;
  sql_template: SqlTemplate;
  timeout_ms: TimeoutMs;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "BoundParameter".
 */
export interface BoundParameter {
  name: Name;
  origin: Origin;
  value: Value;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "StringParam".
 */
export interface StringParam {
  type: Type;
  value: Value1;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "IntegerParam".
 */
export interface IntegerParam {
  type: Type1;
  value: Value2;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "DecimalParam".
 */
export interface DecimalParam {
  type: Type2;
  value: Value3;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "BooleanParam".
 */
export interface BooleanParam {
  type: Type3;
  value: Value4;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "DateParam".
 */
export interface DateParam {
  type: Type4;
  value: Value5;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "VersionPins".
 */
export interface VersionPins {
  catalog_release_id: CatalogReleaseId;
  compiler_version: CompilerVersion;
  contract_schema_version: ContractSchemaVersion;
  policy_version: PolicyVersion;
  renderer_version: RendererVersion;
  source_snapshot_id: SourceSnapshotId;
}
/**
 * This interface was referenced by `ExecutionBundle`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin1;
  parents: Parents;
  producer: Producer;
}
