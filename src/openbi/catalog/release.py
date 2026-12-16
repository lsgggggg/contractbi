"""onboarding checks semantics; storage alone owns the publishing transaction/base CAS."""
from openbi.domain.contracts import (
    AccessContext, CatalogDraft, ConfirmationRecord, CatalogInspectInput,
    CatalogInspectReceipt, CatalogPublishInput, PublishReceipt, Ok, ServiceResult,
)
from openbi.domain.semantics import ContractViolation
from openbi.connections.ports import IngestionRepository, CatalogCommitter
from openbi.connections.errors import IngestionError, refusal
from .validation import validate_catalog, validate_approval


class CatalogService:
    def __init__(self, repository: IngestionRepository, committer: CatalogCommitter):
        self.repository, self.committer = repository, committer

    def inspect_catalog(self, request: CatalogInspectInput,
                        context: AccessContext) -> ServiceResult[CatalogInspectReceipt]:
        try:
            self.repository.require_admin(context)
            draft = self.repository.draft(context.workspace_id, request.draft_id)
            contracts = self.repository.contracts(context.workspace_id, draft.contract_ids)
            diagnostics = []
            try:
                validate_catalog(draft, self.repository.snapshot(context.workspace_id, draft.source_snapshot_id),
                                 contracts, self.repository, context)
            except (IngestionError, ContractViolation) as error:
                diagnostics.append(error.code)
            return Ok(kind='ok', value=CatalogInspectReceipt(draft=draft, contracts=contracts,
                         diagnostics=diagnostics, draft_hash=draft.content_hash))
        except IngestionError as error: return refusal(error)

    def publish_catalog(self, draft: CatalogDraft, approval: ConfirmationRecord,
                        context: AccessContext, base_catalog_release_id: str | None) -> ServiceResult[PublishReceipt]:
        try:
            self.repository.require_admin(context)
            canonical = self.repository.draft(context.workspace_id, draft.draft_id)
            if canonical != draft: raise IngestionError('invalid_contract', 'canonical draft mismatch')
            contracts = self.repository.contracts(context.workspace_id, draft.contract_ids)
            validate_catalog(draft, self.repository.snapshot(context.workspace_id, draft.source_snapshot_id),
                             contracts, self.repository, context)
            validate_approval(draft, approval, contracts, context)
            # No separate current-pointer read here: the storage transaction checks
            # base, policy and source again and commits everything atomically.
            return self.committer.publish_catalog(draft, approval, context, base_catalog_release_id)
        except ContractViolation as error: return refusal(IngestionError(error.code, error.rule))
        except IngestionError as error: return refusal(error)

    def publish_catalog_request(self, request: CatalogPublishInput,
                                context: AccessContext) -> ServiceResult[PublishReceipt]:
        try:
            self.repository.require_admin(context)
            draft = self.repository.draft(context.workspace_id, request.draft_id)
            confirmation = self.repository.confirmation(context.workspace_id, request.confirmation_id)
            return self.publish_catalog(draft, confirmation, context, request.base_catalog_release_id)
        except IngestionError as error: return refusal(error)
