"""Create read-only connections from an administrator's registered resource."""
from pathlib import Path
from openbi.domain.contracts import (
    AccessContext, ConnectionSpec, ConnectionReceipt, ConnectionRecord,
    ConnectionArtifact, Ok, ServiceResult,
)
from openbi.domain.hashing import content_hash
from openbi.domain.semantics import validate_domain, ContractViolation
from .errors import IngestionError, require, refusal
from .ports import IngestionRepository
from .resources import ResourceFiles


class ConnectionService:
    def __init__(self, repository: IngestionRepository, files: ResourceFiles):
        self.repository, self.files = repository, files

    def create_connection(self, request: ConnectionSpec,
                          context: AccessContext) -> ServiceResult[ConnectionReceipt]:
        try:
            self.repository.require_admin(context)
            require(context.identity_mode == 'local_owner' and request.workspace_id == context.workspace_id,
                    'connection workspace and identity', 'access_denied')
            validate_domain('ConnectionSpec', request.model_dump(mode='json'))
            scope = {entry.table_id: set(entry.column_ids) for entry in request.scope}
            require(len(scope) == len(request.scope) and all(
                len(entry.column_ids) == len(set(entry.column_ids)) for entry in request.scope),
                'unique connection scope')
            resource = self.repository.resource(context.workspace_id, request.location_ref)
            require(resource.kind == {'csv_import': 'csv', 'duckdb': 'duckdb'}[request.kind],
                    'connection resource kind', 'import_rejected')
            self.files.read(Path(resource.canonical_path), resource)
            record = ConnectionRecord(connection=request, resource_id=resource.resource_id,
                content_hash=content_hash('connection_spec', request.model_dump(mode='json')))
            self.repository.put_artifact(ConnectionArtifact(record_id=request.object_id,
                workspace_id=context.workspace_id, record_type='connection_record',
                content_hash=content_hash('connection_record', record.model_dump(mode='json')), payload=record))
            return Ok(kind='ok', value=ConnectionReceipt(connection_id=request.object_id,
                location_ref=resource.resource_id, source_snapshot_id=None, read_only=True))
        except IngestionError as error:
            return refusal(error)
        except ContractViolation as error:
            return refusal(IngestionError(error.code, error.rule))
