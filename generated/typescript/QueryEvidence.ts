/* GENERATED from contracts/models; DO NOT EDIT. */

export type AstHash = string;
export type ContractIds = string[];
export type Dialect = "duckdb";
export type ExplanationCodes = string[];
export type MetricIds = string[];
export type ObjectId = string;
export type ParameterNames = string[];
export type CatalogReleaseId = string;
export type CompilerVersion = string;
export type ContractSchemaVersion = "1.0.0";
export type PolicyVersion = number;
export type RendererVersion = string;
export type SourceSnapshotId = string;
export type PlanId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type QueryId = string;
export type Redacted = true;
export type SchemaVersion = "openbi/query_evidence/v1";
export type SqlTemplate = string | null;
export type WorkspaceId = string;

export interface QueryEvidence {
  ast_hash: AstHash;
  contract_ids: ContractIds;
  dialect: Dialect;
  explanation_codes: ExplanationCodes;
  metric_ids: MetricIds;
  object_id: ObjectId;
  parameter_names: ParameterNames;
  pins: VersionPins;
  plan_id: PlanId;
  provenance: Provenance;
  query_id: QueryId;
  redacted: Redacted;
  schema_version: SchemaVersion;
  sql_template: SqlTemplate;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `QueryEvidence`'s JSON-Schema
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
 * This interface was referenced by `QueryEvidence`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
