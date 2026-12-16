/* GENERATED from contracts/models; DO NOT EDIT. */

export type Bytes = number;
export type Columns = number;
export type Rows = number;
export type Mode = "offline" | "live";
export type AuthPresent = boolean;
export type Capabilities = string[];
export type Configured = boolean;
export type ProviderId = string;
export type Providers = ProviderConfig[];
export type Concurrency = number;
export type MaxBytes = number;
export type MaxRows = number;
export type MemoryMib = number;
export type QueueCapacity = number;
export type TempMib = number;
export type Threads = number;
export type TimeoutMs = number;

export interface PublicSettings {
  import_limits: ImportLimits;
  mode: Mode;
  providers: Providers;
  query: QuerySettings;
}
/**
 * This interface was referenced by `PublicSettings`'s JSON-Schema
 * via the `definition` "ImportLimits".
 */
export interface ImportLimits {
  bytes: Bytes;
  columns: Columns;
  rows: Rows;
}
/**
 * This interface was referenced by `PublicSettings`'s JSON-Schema
 * via the `definition` "ProviderConfig".
 */
export interface ProviderConfig {
  auth_present: AuthPresent;
  capabilities: Capabilities;
  configured: Configured;
  provider_id: ProviderId;
}
/**
 * This interface was referenced by `PublicSettings`'s JSON-Schema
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
