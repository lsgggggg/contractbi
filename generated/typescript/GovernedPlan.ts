/* GENERATED from contracts/models; DO NOT EDIT. */

export type AccessContextId = string;
/**
 * @minItems 1
 */
export type ContractIds = [string, ...string[]];
export type From = string;
export type To = string;
export type Dependencies = Dependency[];
export type GuaranteeStatus = "none";
export type ObjectId = string;
export type PermitId = null;
export type CatalogReleaseId = string;
export type CompilerVersion = string;
export type ContractSchemaVersion = "1.0.0";
export type PolicyVersion = number;
export type RendererVersion = string;
export type SourceSnapshotId = string;
export type ProposalId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
/**
 * @minItems 1
 */
export type QueryIds = [string, ...string[]];
export type RequestId = string;
export type SchemaVersion = "openbi/governed_plan/v1";
export type WorkspaceId = string;

export interface GovernedPlan {
  access_context_id: AccessContextId;
  contract_ids: ContractIds;
  dependencies: Dependencies;
  guarantee_status: GuaranteeStatus;
  object_id: ObjectId;
  permit_id: PermitId;
  pins: VersionPins;
  proposal_id: ProposalId;
  provenance: Provenance;
  query_ids: QueryIds;
  request_id: RequestId;
  schema_version: SchemaVersion;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `GovernedPlan`'s JSON-Schema
 * via the `definition` "Dependency".
 */
export interface Dependency {
  from: From;
  to: To;
}
/**
 * This interface was referenced by `GovernedPlan`'s JSON-Schema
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
 * This interface was referenced by `GovernedPlan`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
