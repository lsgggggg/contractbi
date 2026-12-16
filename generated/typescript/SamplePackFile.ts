/* GENERATED from contracts/models; DO NOT EDIT. */

export type Encoding = "utf-8";
export type Format = "csv";
export type RelativePath = string;
export type Sha256 = string;
export type TableId = string;

export interface SamplePackFile {
  encoding: Encoding;
  format: Format;
  relative_path: RelativePath;
  sha256: Sha256;
  table_id: TableId;
}
