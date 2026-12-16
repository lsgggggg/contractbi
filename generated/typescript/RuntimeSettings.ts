/* GENERATED from contracts/models; DO NOT EDIT. */

export type AllowedResourceRoots = string[];
export type DataDir = string;
export type Host = string;
export type Bytes = number;
export type Columns = number;
export type Rows = number;
export type Mode = "offline" | "live";
export type MaxAttempts = number;
export type MaxOutputTokens = number;
export type Auth = "bearer";
export type BaseUrl = string;
export type Model = string;
export type ProviderId = string;
export type SecretRef = string;
export type Providers = ProviderSetting[];
export type TimeoutSeconds = number;
export type Port = number;
export type Concurrency = number;
export type MaxBytes = number;
export type MaxRows = number;
export type MemoryMib = number;
export type QueueCapacity = number;
export type TempMib = number;
export type Threads = number;
export type TimeoutMs = number;

export interface RuntimeSettings {
  allowed_resource_roots: AllowedResourceRoots;
  data_dir: DataDir;
  host: Host;
  import_limits: ImportLimits;
  mode: Mode;
  model: ModelSettings;
  port: Port;
  query: QuerySettings;
}
/**
 * This interface was referenced by `RuntimeSettings`'s JSON-Schema
 * via the `definition` "ImportLimits".
 */
export interface ImportLimits {
  bytes: Bytes;
  columns: Columns;
  rows: Rows;
}
/**
 * This interface was referenced by `RuntimeSettings`'s JSON-Schema
 * via the `definition` "ModelSettings".
 */
export interface ModelSettings {
  max_attempts: MaxAttempts;
  max_output_tokens: MaxOutputTokens;
  providers: Providers;
  timeout_seconds: TimeoutSeconds;
}
/**
 * This interface was referenced by `RuntimeSettings`'s JSON-Schema
 * via the `definition` "ProviderSetting".
 */
export interface ProviderSetting {
  auth: Auth;
  base_url: BaseUrl;
  model: Model;
  provider_id: ProviderId;
  secret_ref: SecretRef;
}
/**
 * This interface was referenced by `RuntimeSettings`'s JSON-Schema
 * via the `definition` "QuerySettings".
 */
export interface QuerySettings {
  concurrency: Concurrency;
  max_bytes: MaxBytes;
  max_rows: MaxRows;
  memory_mib: MemoryMib;
  queue_capacity: QueueCapacity;
  temp_mib: TempMib;
  threads: Threads;
  timeout_ms: TimeoutMs;
}
