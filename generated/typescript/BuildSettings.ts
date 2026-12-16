/* GENERATED from contracts/models; DO NOT EDIT. */

export type EvidenceDir = string;
export type NodeHeapMib = number;
export type RunDir = string;
export type TestWorkers = number;
export type ToolRoot = string;
export type ToolchainFile = string;

export interface BuildSettings {
  evidence_dir: EvidenceDir;
  node_heap_mib: NodeHeapMib;
  run_dir: RunDir;
  test_workers: TestWorkers;
  tool_root: ToolRoot;
  toolchain_file: ToolchainFile;
}
