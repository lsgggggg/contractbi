/* GENERATED from contracts/models; DO NOT EDIT. */

export type BootstrapFileRef = string;
export type InstanceId = string;
export type Mode = "offline" | "live";
export type Pid = number;
export type Url = string;

export interface UpReceipt {
  bootstrap_file_ref: BootstrapFileRef;
  instance_id: InstanceId;
  mode: Mode;
  pid: Pid;
  url: Url;
}
