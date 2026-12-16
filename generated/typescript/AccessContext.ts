/* GENERATED from contracts/models; DO NOT EDIT. */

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
 * This interface was referenced by `AccessContext`'s JSON-Schema
 * via the `definition` "Attribute".
 */
export interface Attribute {
  name: Name;
  value: Value;
}
/**
 * This interface was referenced by `AccessContext`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
