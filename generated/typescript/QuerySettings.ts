/* GENERATED from contracts/models; DO NOT EDIT. */

export type Concurrency = number;
export type MaxBytes = number;
export type MaxRows = number;
export type MemoryMib = number;
export type QueueCapacity = number;
export type TempMib = number;
export type Threads = number;
export type TimeoutMs = number;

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
