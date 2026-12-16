"""Trusted installation workspace creation and onboarding's atomic catalog publication adapter."""
from sqlalchemy import insert, update, select, func
from openbi.domain.contracts import (WorkspaceReceipt, WorkspaceCreateInput, PolicyRelease,
    PolicyEntry, ArtifactACL, CatalogRelease, SourceSnapshot, ContractRecord, Ok, PublishReceipt,
    CatalogDraft, ConfirmationRecord, AccessContext, ID, ServiceResult, Provenance, CatalogMetric)
from openbi.domain.hashing import content_hash
from openbi.storage.repositories import Artifacts, Workspaces, envelope, new_id, auxiliary
from openbi.storage import models as m
from openbi.storage.errors import StateError, service

class WorkspaceService:
    def __init__(self,database,installation_actor_id):
        self.db,self.installation_actor_id=database,installation_actor_id
    @service
    def create_workspace(self,request: WorkspaceCreateInput,operator_actor_id):
        if operator_actor_id!=self.installation_actor_id: raise StateError('access_denied')
        with self.db.transaction() as c:
            try: old=Workspaces(c).get(request.workspace_id)
            except StateError: old=None
            if old:
                if old.label!=request.label or old.kind!=request.kind or old.owner_actor_id!=operator_actor_id:
                    raise StateError('version_conflict')
                return Ok(kind='ok',value=WorkspaceReceipt(workspace_id=old.workspace_id,kind=old.kind,
                            owner_actor_id=old.owner_actor_id,policy_version=old.policy_version,reused=True))
            c.execute(insert(m.workspaces).values(workspace_id=request.workspace_id,label=request.label,
                 kind=request.kind,owner_actor_id=operator_actor_id,policy_version=1,active_catalog_id=None))
            policy=PolicyRelease(**envelope('policy_release',new_id('policy'),request.workspace_id),version=1,
                default='deny',grants=[PolicyEntry(actor_id=operator_actor_id,actions=['admin'],metric_ids=[],
                 column_ids=[],row_filters=[])],denies=[],synthetic_only=request.kind=='synthetic_demo',
                 content_hash='sha256:'+'0'*64)
            data=policy.model_dump(mode='json');data['content_hash']=content_hash('policy_release',data)
            policy=PolicyRelease.model_validate(data)
            acl=ArtifactACL(workspace_id=request.workspace_id,owner_actor_id=operator_actor_id,readers=[],
                           required_metric_ids=[],required_column_ids=[],authorization_fingerprint=None)
            Artifacts(self.db,c).put(policy,acl)
            return Ok(kind='ok',value=WorkspaceReceipt(workspace_id=request.workspace_id,kind=request.kind,
                         owner_actor_id=operator_actor_id,policy_version=1,reused=False))

class CatalogTransactions:
    """Legacy explicit-release adapter; new onboarding consumers use CatalogPublisher."""
    def __init__(self,database,authorizer): self.db,self.auth=database,authorizer
    @service
    def publish_catalog(self,release: CatalogRelease,draft,approval,context,base_catalog_release_id):
        with self.db.transaction() as c:
            self.auth.current(c,context,'admin')
            workspace=Workspaces(c).get(context.workspace_id)
            if workspace.active_catalog_id!=base_catalog_release_id: raise StateError('version_conflict')
            a=Artifacts(self.db,c)
            from openbi.domain.contracts import CatalogDraft, ConfirmationRecord
            stored_draft=a.get(context.workspace_id,'catalog_draft',draft.draft_id,CatalogDraft)
            if stored_draft!=draft: raise StateError('stale_catalog')
            confirmations=[v for v in a.graph(context.workspace_id) if v.get('record_type')=='confirmation_record']
            if not any(v['payload']==approval.model_dump(mode='json') for v in confirmations):
                raise StateError('access_denied')
            if (release.workspace_id!=context.workspace_id or release.status!='published' or
                release.approved_by!=context.actor_id or approval.approved_by!=context.actor_id or
                approval.approval.draft_id!=draft.draft_id or approval.approval.draft_hash!=draft.content_hash or
                set(release.contract_ids)!=set(draft.contract_ids) or set(approval.approval.contract_ids)!=set(draft.contract_ids) or
                release.source_snapshot_id!=draft.source_snapshot_id or release.dimensions!=draft.dimensions):
                raise StateError('stale_catalog')
            a.get(context.workspace_id,'source_snapshot',release.source_snapshot_id,SourceSnapshot)
            contracts={}
            for identifier in release.contract_ids:
                contract=a.get(context.workspace_id,'contract_record',identifier,ContractRecord)
                contracts[identifier]=contract.model_dump(mode='json')
                if contract.confirmation!='confirmed' or contract.source_snapshot_id!=release.source_snapshot_id:
                    raise StateError('stale_catalog')
            from openbi.domain.semantics import validate_domain
            validate_domain('CatalogRelease',release.model_dump(mode='json'),contracts)
            acl=ArtifactACL(workspace_id=context.workspace_id,owner_actor_id=workspace.owner_actor_id,readers=[],
                            required_metric_ids=[],required_column_ids=[],authorization_fingerprint=None)
            a.put(release,acl)
            from openbi.storage.references import ReferenceResolver
            resolver=ReferenceResolver(self.db,c)
            resolver.check(release)
            resolver.check(auxiliary(approval,'confirmation_record',new_id('check_confirmation'),context.workspace_id))
            clause=(m.workspaces.c.workspace_id==context.workspace_id,
                m.workspaces.c.active_catalog_id.is_(None) if base_catalog_release_id is None else
                m.workspaces.c.active_catalog_id==base_catalog_release_id)
            if c.execute(update(m.workspaces).where(*clause).values(active_catalog_id=release.object_id)).rowcount!=1:
                raise StateError('version_conflict')
            return Ok(kind='ok',value=PublishReceipt(draft_id=draft.draft_id,catalog_release_id=release.object_id,
                  source_snapshot_id=release.source_snapshot_id,policy_version=workspace.policy_version,active=True))


class CatalogPublisher:
    """Frozen contract port: onboarding validates in the same connection as the final CAS."""
    def __init__(self,database,authorizer):self.db,self.auth=database,authorizer

    @service
    def publish_catalog(self,draft: CatalogDraft,approval: ConfirmationRecord,context: AccessContext,
                        base_catalog_release_id: ID|None) -> ServiceResult[PublishReceipt]:
        from openbi.storage.ingestion import _IngestionView
        from openbi.catalog.metrics import catalog_configuration
        from openbi.catalog.validation import validate_catalog,validate_approval
        from openbi.domain.semantics import validate_domain
        from openbi.storage.references import ReferenceResolver
        with self.db.transaction() as c:
            repository=_IngestionView(self.db,self.auth,c,context)
            workspace=Workspaces(c).get(context.workspace_id)
            if workspace.active_catalog_id!=base_catalog_release_id:raise StateError('version_conflict')
            canonical=repository.draft(context.workspace_id,draft.draft_id)
            if canonical!=draft:raise StateError('stale_catalog')
            confirmations=[v for v in repository.a.graph(context.workspace_id)
                           if v.get('record_type')=='confirmation_record']
            if not any(v['payload']==approval.model_dump(mode='json') for v in confirmations):
                raise StateError('access_denied')
            source=repository.snapshot(context.workspace_id,draft.source_snapshot_id)
            contracts=repository.contracts(context.workspace_id,draft.contract_ids)
            # Domain rules stay in their owner. These calls use this bound
            # repository, so configuration bytes/policy/approval cannot drift.
            validate_catalog(draft,source,contracts,repository,context)
            validate_approval(draft,approval,contracts,context)
            configuration=catalog_configuration(draft,contracts,repository,context.workspace_id)
            names={entry.contract_id:entry for entry in configuration.metrics}
            effective=[]
            for contract in contracts:
                data=contract.model_dump(mode='json')
                data.update(object_id=new_id('contract'),confirmation='confirmed',revision=contract.revision+1,
                    provenance=Provenance(origin='derived',producer='manual_confirmation',
                        parents=[contract.object_id]).model_dump(mode='json'))
                effective.append(ContractRecord.model_validate(data))
            release_no=c.execute(select(func.coalesce(func.max(m.catalog_releases.c.version),0)).where(
                m.catalog_releases.c.workspace_id==context.workspace_id)).scalar_one()+1
            release=CatalogRelease(**envelope('catalog_release',new_id('cat'),context.workspace_id),
                release_no=release_no,source_snapshot_id=source.object_id,
                contract_ids=[v.object_id for v in effective],dimensions=draft.dimensions,
                relations=configuration.relations,status='published',approved_by=context.actor_id,
                published_at=approval.approved_at,content_hash='sha256:'+'0'*64,
                metrics=[CatalogMetric(metric_id=confirmed.metric_id,contract_id=confirmed.object_id,
                    label=names[original.object_id].label) for original,confirmed in zip(contracts,effective)])
            data=release.model_dump(mode='json');data['content_hash']=content_hash('catalog_release',data)
            release=CatalogRelease.model_validate(data)
            validate_domain('CatalogRelease',data,{v.object_id:v.model_dump(mode='json') for v in effective})
            repository.require_admin(context)
            acl=ArtifactACL(workspace_id=context.workspace_id,owner_actor_id=workspace.owner_actor_id,
                readers=[],required_metric_ids=[],required_column_ids=[],authorization_fingerprint=None)
            for contract in effective:repository.a.put(contract,acl)
            repository.a.put(release,acl)
            resolver=ReferenceResolver(self.db,c);resolver.check(release)
            resolver.check(auxiliary(approval,'confirmation_record','confirmation_check',context.workspace_id))
            clause=(m.workspaces.c.workspace_id==context.workspace_id,
                m.workspaces.c.active_catalog_id.is_(None) if base_catalog_release_id is None else
                m.workspaces.c.active_catalog_id==base_catalog_release_id)
            if c.execute(update(m.workspaces).where(*clause).values(active_catalog_id=release.object_id)).rowcount!=1:
                raise StateError('version_conflict')
            return Ok(kind='ok',value=PublishReceipt(draft_id=draft.draft_id,catalog_release_id=release.object_id,
                source_snapshot_id=source.object_id,policy_version=workspace.policy_version,active=True))
