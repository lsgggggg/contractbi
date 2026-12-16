"""Context-bound onboarding persistence adapter; payloads and content stay immutable."""
from functools import wraps
from pathlib import Path
import os
import stat
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from openbi.domain.contracts import (
    AccessContext, ArtifactRecord, ArtifactACL, ResourceRecord, SourceSnapshot,
    CatalogDraft, ContractRecord, EvidenceRecord, ContentArtifact, ContentArtifactRecord,
    ImportReceipt, ConfirmationRecord, ConnectionRecord, PolicyRelease, ID,
)
from openbi.domain.hashing import bytes_hash, canonical_json, content_hash
from openbi.connections.errors import IngestionError
from .repositories import Artifacts, Workspaces, auxiliary
from .errors import StateError


def ingestion_call(method):
    """onboarding's internal port raises safe IngestionError, never a driver exception."""
    @wraps(method)
    def call(*args,**kwargs):
        try:
            return method(*args,**kwargs)
        except StateError as error:
            raise IngestionError(error.code,'state adapter') from error
        except (OSError,SQLAlchemyError) as error:
            raise IngestionError('storage_unavailable','state adapter') from error
        except ValidationError as error:
            raise IngestionError('invalid_contract','state adapter') from error
    return call


def stored_record(record: ArtifactRecord) -> ArtifactRecord:
    """Verify the port's payload digest or canonical record digest before wrapping."""
    record=TypeAdapter(ArtifactRecord).validate_python(record.model_dump(mode='json'))
    raw=record.model_dump(mode='json')
    payload=record.payload.model_dump(mode='json')
    if record.content_hash not in {content_hash(record.record_type,raw),
                                  content_hash(record.record_type,payload)}:
        raise StateError('invalid_contract')
    identifier=record.record_id
    # onboarding uses the ConnectionSpec ID for its enclosing ConnectionRecord too.
    # Separate only that metadata identity; object/provenance references keep
    # targeting the unchanged ConnectionSpec. Wildcard lookup stays strict.
    if isinstance(record.payload,ConnectionRecord) and identifier==record.payload.connection.object_id:
        identifier='connection_meta_' + bytes_hash(identifier.encode('ascii'))[7:47]
    return auxiliary(record.payload,record.record_type,identifier,record.workspace_id)


def content_record(identifier: ID,workspace: ID,data: bytes,media_type: str) -> ContentArtifactRecord:
    metadata=ContentArtifact(content_hash=bytes_hash(data),media_type=media_type)
    return auxiliary(metadata,'content_artifact',identifier,workspace)


def import_key(workspace: ID,pack_id: str,version: str) -> ID:
    return 'import_' + bytes_hash(canonical_json([workspace,pack_id,version]))[7:47]


def analysis_key(snapshot_id: ID) -> ID:
    return 'analysis_' + bytes_hash(snapshot_id.encode('ascii'))[7:47]


def candidate_bytes(database,path: Path) -> bytes:
    path=database.guard.inside(Path(path))
    if not path.is_relative_to(database.data_dir):raise StateError('unsafe_data_dir')
    relative=path.relative_to(database.data_dir)
    if not relative.parts:raise StateError('unsafe_data_dir')
    directory=os.open(database.data_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        for component in relative.parts[:-1]:
            child=os.open(component,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=directory)
            os.close(directory);directory=child
        descriptor=os.open(relative.parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
    finally:os.close(directory)
    with os.fdopen(descriptor,'rb') as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_dev!=database.guard.identity.device:
            raise StateError('unsafe_data_dir')
        raw=stream.read();after=os.fstat(stream.fileno())
    database.guard.inside(path);live=path.stat()
    identity=lambda value:(value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns)
    if identity(before)!=identity(after) or identity(live)!=identity(after):raise StateError('stale_source')
    return raw


class _IngestionView:
    """Private connection-bound reader/writer; never starts another transaction."""
    def __init__(self,database,authorizer,connection,context: AccessContext):
        self.db,self.auth,self.c,self.context=database,authorizer,connection,context
        self.a=Artifacts(database,connection)
        self.require_admin(context)

    def require_admin(self,context: AccessContext) -> None:
        if context!=self.context or context.identity_mode!='local_owner':
            raise StateError('access_denied')
        self.auth.current(self.c,context,'admin')

    def _workspace(self,workspace: ID) -> None:
        if workspace!=self.context.workspace_id:
            raise StateError('access_denied')

    def workspace_kind(self,workspace_id: ID) -> str:
        self._workspace(workspace_id)
        return Workspaces(self.c).get(workspace_id).kind

    def put_artifact(self,record: ArtifactRecord,content: bytes|None=None) -> None:
        self._workspace(record.workspace_id)
        record=stored_record(record)
        acl=ArtifactACL(workspace_id=record.workspace_id,owner_actor_id=self.context.actor_id,
            readers=[],required_metric_ids=[],required_column_ids=[],authorization_fingerprint=None)
        if content is not None:
            if not isinstance(record,ContentArtifactRecord):raise StateError('invalid_contract')
            self.a.put_content(record,content,acl)
        else:
            self.a.put(record,acl)
        if isinstance(record.payload,ConnectionRecord):
            self.a.put(record.payload.connection,acl)

    def _get(self,workspace,kind,identifier,expected_type):
        self._workspace(workspace)
        return self.a.get(workspace,kind,identifier,expected_type)

    def resource(self,workspace_id: ID,resource_id: ID) -> ResourceRecord:
        return self._get(workspace_id,'resource_record',resource_id,ResourceRecord)
    def snapshot(self,workspace_id: ID,snapshot_id: ID) -> SourceSnapshot:
        return self._get(workspace_id,'source_snapshot',snapshot_id,SourceSnapshot)
    def draft(self,workspace_id: ID,draft_id: ID) -> CatalogDraft:
        return self._get(workspace_id,'catalog_draft',draft_id,CatalogDraft)
    def contracts(self,workspace_id: ID,contract_ids: list[ID]) -> list[ContractRecord]:
        return [self._get(workspace_id,'contract_record',id,ContractRecord) for id in contract_ids]
    def evidence(self,workspace_id: ID,evidence_id: ID) -> EvidenceRecord:
        return self._get(workspace_id,'evidence_record',evidence_id,EvidenceRecord)
    def content(self,workspace_id: ID,artifact_id: ID) -> bytes:
        self._workspace(workspace_id)
        return self.a.content(workspace_id,artifact_id)
    def policy(self,context: AccessContext) -> PolicyRelease:
        self.require_admin(context)
        return self.auth.policy(self.c,context.workspace_id)

    def imported(self,workspace_id: ID,pack_id: str,version: str,digest: str) -> ImportReceipt|None:
        self._workspace(workspace_id)
        identifier=import_key(workspace_id,pack_id,version)
        if self.a.row(workspace_id,'content_artifact',identifier) is None:return None
        receipt=ImportReceipt.model_validate_json(self.content(workspace_id,identifier))
        if receipt.manifest_hash!=digest:raise StateError('idempotency_conflict')
        return receipt

    def commit_confirmation(self,workspace_id: ID,confirmation_id: ID,record: ConfirmationRecord) -> None:
        self._workspace(workspace_id)
        if record.approved_by!=self.context.actor_id:raise StateError('access_denied')
        self.put_artifact(auxiliary(record,'confirmation_record',confirmation_id,workspace_id))

    def confirmation(self,workspace_id: ID,confirmation_id: ID) -> ConfirmationRecord:
        return self._get(workspace_id,'confirmation_record',confirmation_id,ConfirmationRecord)

    def commit_import(self,snapshot: SourceSnapshot,draft: CatalogDraft,contracts: list[ContractRecord],
                      artifacts: list[ArtifactRecord],data_path: Path,receipt: ImportReceipt,
                      pack_id: str,version: str,contents: tuple[tuple[ContentArtifactRecord,bytes],...]) -> None:
        workspace=self.context.workspace_id
        if (snapshot.workspace_id!=workspace or draft.source_snapshot_id!=snapshot.object_id or
            receipt.source_snapshot_id!=snapshot.object_id or receipt.catalog_draft_id!=draft.draft_id or
            receipt.data_revision!=snapshot.data_revision or receipt.reused or
            set(draft.contract_ids)!={value.object_id for value in contracts} or
            any(value.workspace_id!=workspace or value.source_snapshot_id!=snapshot.object_id for value in contracts)):
            raise StateError('invalid_contract')
        if self.imported(workspace,pack_id,version,receipt.manifest_hash) is not None:
            raise StateError('idempotency_conflict')
        # onboarding creates the candidate beneath Settings.data_dir. No arbitrary path
        # is admitted here, even if a caller bypasses onboarding's resource validation.
        database_bytes=candidate_bytes(self.db,data_path)
        records={(r.record_type,r.record_id):r for r in artifacts}
        if len(records)!=len(artifacts):raise StateError('invalid_contract')
        blobs={r.record_id:(r,data) for r,data in contents}
        expected={r.record_id for r in artifacts if isinstance(r,ContentArtifactRecord)}
        if len(blobs)!=len(contents) or set(blobs)!=expected or any(
                records.get(('content_artifact',id))!=record for id,(record,_) in blobs.items()):
            raise StateError('invalid_contract')
        acl=ArtifactACL(workspace_id=workspace,owner_actor_id=self.context.actor_id,readers=[],
            required_metric_ids=[],required_column_ids=[],authorization_fingerprint=None)
        self.a.put(snapshot,acl)
        for contract in contracts:self.a.put(contract,acl)
        for record in artifacts:self.put_artifact(record)
        stored_draft=self.draft(workspace,draft.draft_id)
        if stored_draft!=draft:raise StateError('invalid_contract')
        for record,data in contents:self.put_artifact(record,data)
        self.put_artifact(content_record(analysis_key(snapshot.object_id),workspace,database_bytes,
            'application/octet-stream'),database_bytes)
        receipt_bytes=canonical_json(receipt.model_dump(mode='json'))
        self.put_artifact(content_record(import_key(workspace,pack_id,version),workspace,receipt_bytes,
            'application/json'),receipt_bytes)
        from .references import ReferenceResolver
        resolver=ReferenceResolver(self.db,self.c)
        resolver.check(snapshot)
        for contract in contracts:resolver.check(contract)
        resolver.check(auxiliary(draft,'catalog_draft',draft.draft_id,workspace))
        self.require_admin(self.context)


class IngestionRepository:
    """One trusted context per request, implementing onboarding's unchanged internal port."""
    def __init__(self,database,authorizer,context: AccessContext):
        self.db,self.auth,self.context=database,authorizer,context.model_copy(deep=True)

    @ingestion_call
    def _call(self,method,*args,write=False):
        with self.db.transaction(write=write) as c:
            view=_IngestionView(self.db,self.auth,c,self.context)
            return getattr(view,method)(*args)

    def require_admin(self,context: AccessContext) -> None:return self._call('require_admin',context)
    def workspace_kind(self,workspace_id: ID) -> str:return self._call('workspace_kind',workspace_id)
    def put_artifact(self,record: ArtifactRecord,content: bytes|None=None) -> None:
        return self._call('put_artifact',record,content,write=True)
    def resource(self,workspace_id: ID,resource_id: ID) -> ResourceRecord:return self._call('resource',workspace_id,resource_id)
    def snapshot(self,workspace_id: ID,snapshot_id: ID) -> SourceSnapshot:return self._call('snapshot',workspace_id,snapshot_id)
    def draft(self,workspace_id: ID,draft_id: ID) -> CatalogDraft:return self._call('draft',workspace_id,draft_id)
    def contracts(self,workspace_id: ID,contract_ids: list[ID]) -> list[ContractRecord]:return self._call('contracts',workspace_id,contract_ids)
    def evidence(self,workspace_id: ID,evidence_id: ID) -> EvidenceRecord:return self._call('evidence',workspace_id,evidence_id)
    def content(self,workspace_id: ID,artifact_id: ID) -> bytes:return self._call('content',workspace_id,artifact_id)
    def policy(self,context: AccessContext) -> PolicyRelease:return self._call('policy',context)
    def imported(self,workspace_id: ID,pack_id: str,version: str,content_hash: str) -> ImportReceipt|None:
        return self._call('imported',workspace_id,pack_id,version,content_hash)
    def commit_import(self,snapshot: SourceSnapshot,draft: CatalogDraft,contracts: list[ContractRecord],
                      artifacts: list[ArtifactRecord],data_path: Path,receipt: ImportReceipt,
                      pack_id: str,version: str,contents: tuple[tuple[ContentArtifactRecord,bytes],...]) -> None:
        return self._call('commit_import',snapshot,draft,contracts,artifacts,data_path,receipt,
                          pack_id,version,contents,write=True)
    def commit_confirmation(self,workspace_id: ID,confirmation_id: ID,record: ConfirmationRecord) -> None:
        return self._call('commit_confirmation',workspace_id,confirmation_id,record,write=True)
    def confirmation(self,workspace_id: ID,confirmation_id: ID) -> ConfirmationRecord:
        return self._call('confirmation',workspace_id,confirmation_id)
    @ingestion_call
    def analysis_path(self,workspace_id: ID,snapshot_id: ID) -> Path:
        """Trusted executor only; verifies committed content before returning a path."""
        with self.db.transaction(write=False) as c:
            view=_IngestionView(self.db,self.auth,c,self.context)
            view.snapshot(workspace_id,snapshot_id)
            metadata=view._get(workspace_id,'content_artifact',analysis_key(snapshot_id),ContentArtifact)
            view.content(workspace_id,analysis_key(snapshot_id))
            return self.db.guard.inside(self.db.store.directory/(metadata.content_hash[7:]+'.json'))
