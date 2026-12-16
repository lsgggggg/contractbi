/* GENERATED from contracts/models; DO NOT EDIT. */

export type BaseCatalogReleaseId = string | null;
export type ConfirmationId = string;
export type DraftId = string;

export interface CatalogPublishInput {
  base_catalog_release_id: BaseCatalogReleaseId;
  confirmation_id: ConfirmationId;
  draft_id: DraftId;
}
