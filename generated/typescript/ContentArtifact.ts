/* GENERATED from contracts/models; DO NOT EDIT. */

export type ContentHash = string;
export type MediaType = "text/plain" | "application/json" | "text/csv" | "application/octet-stream";

/**
 * Metadata for the existing raw content artifact reference; bytes stored separately.
 */
export interface ContentArtifact {
  content_hash: ContentHash;
  media_type: MediaType;
}
