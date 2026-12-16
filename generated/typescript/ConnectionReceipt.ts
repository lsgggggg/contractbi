/* GENERATED from contracts/models; DO NOT EDIT. */

export type ConnectionId = string;
export type LocationRef = string;
export type ReadOnly = true;
export type SourceSnapshotId = string | null;

export interface ConnectionReceipt {
  connection_id: ConnectionId;
  location_ref: LocationRef;
  read_only: ReadOnly;
  source_snapshot_id: SourceSnapshotId;
}
