"""Hash-bound decision including immutable names; import never auto-confirms."""
from openbi.domain.contracts import (
    AccessContext, CatalogApproval, CatalogConfirmationReceipt,
    ConfirmationRecord, Ok, ServiceResult,
)
from openbi.domain.hashing import content_hash
from openbi.domain.semantics import ContractViolation
from openbi.connections.ports import IngestionRepository
from openbi.connections.errors import IngestionError, require, refusal
from openbi.connections.resources import instant
from openbi.catalog.validation import validate_catalog, validate_approval


class ManualConfirmation:
    def __init__(self, repository: IngestionRepository): self.repository = repository

    def confirm_catalog(self, approval: CatalogApproval,
                        context: AccessContext) -> ServiceResult[CatalogConfirmationReceipt]:
        try:
            self.repository.require_admin(context)
            require(context.identity_mode == 'local_owner', 'confirmation trusted owner', 'access_denied')
            draft = self.repository.draft(context.workspace_id, approval.draft_id)
            contracts = self.repository.contracts(context.workspace_id, draft.contract_ids)
            snapshot = self.repository.snapshot(context.workspace_id, draft.source_snapshot_id)
            validate_catalog(draft, snapshot, contracts, self.repository, context)
            record = ConfirmationRecord(approval=approval, approved_by=context.actor_id, approved_at=instant())
            validate_approval(draft, record, contracts, context)
            identifier = 'confirm_' + content_hash('confirmation_record', record.model_dump(mode='json'))[7:47]
            self.repository.commit_confirmation(context.workspace_id, identifier, record)
            return Ok(kind='ok', value=CatalogConfirmationReceipt(confirmation_id=identifier,
                draft_id=draft.draft_id, draft_hash=draft.content_hash))
        except ContractViolation as error:
            return refusal(IngestionError(error.code, error.rule))
        except IngestionError as error: return refusal(error)
