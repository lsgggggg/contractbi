"""Default deny, deny precedence and whole-grant authorization with finite RLS."""
from dataclasses import dataclass
from datetime import datetime, timezone
from sqlalchemy import select
from openbi.domain.contracts import (AccessContext, ArtifactACL, AuthorizedScope, CatalogRelease,
    ContractRecord, SourceSnapshot, PolicyRelease, PolicyEntry, RequestProposal, InPredicate,
    EqPredicate, Ok, Attribute, AuthorizedCatalog, ServiceResult)
from openbi.domain.hashing import canonical_json
from openbi.storage import models as m
from openbi.storage.errors import StateError, service
from openbi.storage.repositories import Artifacts, Workspaces, envelope, new_id
from .fingerprint import permission_fingerprint, query_fingerprint

@dataclass(frozen=True)
class RowRange:
    dimension: str | None
    # None is the full approved domain, not a wildcard column/metric grant.
    values: frozenset[bytes] | None

FULL = RowRange(None,None)

def row_range(predicates):
    if not predicates: return FULL
    dimension=predicates[0].dimension_id
    values=None
    for p in predicates:
        if p.dimension_id!=dimension: raise StateError('unsupported_policy')
        terms=p.values if isinstance(p,InPredicate) else [p.value]
        current={canonical_json(v.model_dump(mode='json')) for v in terms}
        values=current if values is None else values & current
    return RowRange(dimension,frozenset(values or ()))

def union(ranges):
    if any(r.values is None for r in ranges): return FULL
    dimensions={r.dimension for r in ranges if r.values}
    if len(dimensions)>1: raise StateError('unsupported_policy')
    dimension=next(iter(dimensions),None)
    return RowRange(dimension,frozenset(v for r in ranges for v in (r.values or ())))

def normalize_rows(grants,denies,catalog,dependencies):
    allowed=union([row_range(g.row_filters) for g in grants])
    denied=union([row_range(d.row_filters) for d in denies]) if denies else RowRange(None,frozenset())
    if denied.values is None: raise StateError('access_denied')
    if denied.values:
        if allowed.values is None:
            dimension=next((d for d in catalog.dimensions if d.dimension_id==denied.dimension),None)
            if dimension is None or dimension.entity_domain is None or dimension.field.column_id not in dependencies:
                raise StateError('unsupported_policy')
            allowed=RowRange(dimension.dimension_id,frozenset(canonical_json({'type':'string','value':v})
                                                            for v in dimension.entity_domain))
        if allowed.dimension!=denied.dimension: raise StateError('unsupported_policy')
        allowed=RowRange(allowed.dimension,allowed.values-denied.values)
    if allowed.values is None: return []
    if not allowed.values: raise StateError('access_denied')
    from openbi.domain.contracts import ParamValue
    from pydantic import TypeAdapter
    values=[TypeAdapter(ParamValue).validate_json(v) for v in sorted(allowed.values)]
    if len(values)>100: raise StateError('unsupported_policy')
    if len(values)==1:
        return [EqPredicate(dimension_id=allowed.dimension,op='eq',value=values[0])]
    return [InPredicate(dimension_id=allowed.dimension,op='in',values=values)]

class Authorizer:
    def __init__(self, database): self.db=database
    def policy(self,c,workspace):
        state=Workspaces(c).get(workspace)
        row=c.execute(select(m.policy_releases.c.object_id).where(
               m.policy_releases.c.workspace_id==workspace,m.policy_releases.c.version==state.policy_version)).first()
        if row is None: raise StateError('access_denied')
        return Artifacts(self.db,c).get(workspace,'policy_release',row.object_id,PolicyRelease)
    def _identity(self,c,session_id,workspace):
        session=c.execute(select(m.sessions).where(m.sessions.c.session_id==session_id)).mappings().first()
        if (not session or session['revoked'] or
            datetime.fromisoformat(session['expires_at'].replace('Z','+00:00'))<=datetime.now(timezone.utc)):
            raise StateError('access_denied')
        state=Workspaces(c).get(workspace)
        if session['workspace_id'] is not None and session['workspace_id']!=workspace:
            raise StateError('access_denied')
        if session['identity_mode']=='synthetic' and state.kind!='synthetic_demo':
            raise StateError('access_denied')
        if session['identity_mode']=='local_owner' and session['actor_id']!=state.owner_actor_id:
            raise StateError('access_denied')
        return session
    def current(self,c,context: AccessContext,action=None):
        persisted=Artifacts(self.db,c).get(context.workspace_id,'access_context',context.object_id,AccessContext)
        if persisted!=context: raise StateError('access_denied')
        session_id=next((a.value for a in context.attributes if a.name=='session_id'),None)
        if session_id is None: raise StateError('access_denied')
        session=self._identity(c,session_id,context.workspace_id)
        policy=self.policy(c,context.workspace_id)
        if (session['actor_id']!=context.actor_id or session['auth_version']!=context.auth_version or
            session['identity_mode']!=context.identity_mode or policy.version!=context.policy_version or
            context.permission_fingerprint!=permission_fingerprint(context.workspace_id,context.actor_id,
                         context.auth_version,policy.version,policy.content_hash)):
            raise StateError('stale_authorization')
        if context.identity_mode=='synthetic' and not policy.synthetic_only:
            raise StateError('access_denied')
        if action=='admin':
            if any(d.actor_id==context.actor_id and 'admin' in d.actions for d in policy.denies):
                raise StateError('access_denied')
            if not any(g.actor_id==context.actor_id and g.actions==['admin'] for g in policy.grants):
                raise StateError('access_denied')
        elif action is not None and not any(g.actor_id==context.actor_id and action in g.actions and
                                       g.metric_ids and g.column_ids for g in policy.grants):
            raise StateError('access_denied')
        return policy
    @service
    def resolve_access(self,session_id,workspace_id,action):
        if action not in {'read','query','edit','admin'}: raise StateError('invalid_contract')
        with self.db.transaction() as c:
            session=self._identity(c,session_id,workspace_id)
            policy=self.policy(c,workspace_id)
            context=AccessContext(**envelope('access_context',new_id('ctx'),workspace_id),
                actor_id=session['actor_id'],groups=[],attributes=[Attribute(name='session_id',value=session_id)],
                auth_version=session['auth_version'],policy_version=policy.version,
                permission_fingerprint=permission_fingerprint(workspace_id,session['actor_id'],
                    session['auth_version'],policy.version,policy.content_hash),identity_mode=session['identity_mode'])
            acl=ArtifactACL(workspace_id=workspace_id,owner_actor_id=context.actor_id,readers=[],
                           required_metric_ids=[],required_column_ids=[],authorization_fingerprint=None)
            Artifacts(self.db,c).put(context,acl)
            self.current(c,context,None if action=='read' else action)
            return Ok(kind='ok',value=context)
    def scope(self,c,context,proposal,catalog,action='query') -> AuthorizedScope:
        policy=self.current(c,context,action)
        if (proposal.workspace_id!=context.workspace_id or catalog.workspace_id!=context.workspace_id or
            catalog.status!='published' or len(proposal.metric_ids)!=1):
            raise StateError('access_denied')
        a=Artifacts(self.db,c)
        saved=a.get(context.workspace_id,'catalog_release',catalog.object_id,CatalogRelease)
        if saved!=catalog: raise StateError('stale_catalog')
        snapshot=a.get(context.workspace_id,'source_snapshot',catalog.source_snapshot_id,SourceSnapshot)
        records=[a.get(context.workspace_id,'contract_record',x,ContractRecord) for x in catalog.contract_ids]
        contract=next((r for r in records if r.metric_id==proposal.metric_ids[0]),None)
        if not contract or contract.confirmation!='confirmed': raise StateError('access_denied')
        if contract.source_snapshot_id!=snapshot.object_id: raise StateError('stale_catalog')
        dims={d.dimension_id:d for d in catalog.dimensions}
        selected=set(proposal.dimension_ids)|{p.dimension_id for p in proposal.filters}|set(contract.grain)
        if proposal.time is not None: selected.add(proposal.time.field_dimension_id)
        if not selected<=dims.keys(): raise StateError('access_denied')
        table_id=contract.expression.field.table_id if contract.expression.kind=='field' else contract.expression.table_id
        table=next((t for t in snapshot.tables if t.table_id==table_id),None)
        if table is None: raise StateError('invalid_contract')
        dependencies=set(table.primary_key)
        if contract.expression.kind=='field': dependencies.add(contract.expression.field.column_id)
        for d in selected:
            if dims[d].field.table_id!=table_id: raise StateError('unsupported_policy')
            dependencies.add(dims[d].field.column_id)
        relevant=[e for e in policy.grants+policy.denies if e.actor_id==context.actor_id and action in e.actions
                  and (contract.metric_id in e.metric_ids or set(e.column_ids)&dependencies)]
        for entry in relevant:
            for predicate in entry.row_filters:
                dim=dims.get(predicate.dimension_id)
                if dim is None: raise StateError('unsupported_policy')
                dependencies.add(dim.field.column_id)
        if not dependencies <= {col.column_id for col in table.columns}: raise StateError('access_denied')
        grants=[g for g in policy.grants if g.actor_id==context.actor_id and action in g.actions and
                contract.metric_id in g.metric_ids and dependencies<=set(g.column_ids)]
        if not grants: raise StateError('access_denied')
        denies=[d for d in policy.denies if d.actor_id==context.actor_id and action in d.actions and
                (contract.metric_id in d.metric_ids or dependencies & set(d.column_ids))]
        predicates=normalize_rows(grants,denies,catalog,dependencies)
        return AuthorizedScope(context=context,action=action,metric_id=contract.metric_id,
            dependency_columns=sorted(dependencies),row_predicates=predicates,
            fingerprint=query_fingerprint(context,contract.metric_id,dependencies,predicates,action))
    @service
    def authorize_query(self,context,proposal,catalog):
        with self.db.transaction(write=False) as c:
            return Ok(kind='ok',value=self.scope(c,context,proposal,catalog))
    @service
    def authorized_catalog(self,context: AccessContext,catalog: CatalogRelease,
                           action='query') -> ServiceResult[AuthorizedCatalog]:
        """Project trusted names with the same whole-grant checks used by queries."""
        from openbi.domain.semantics import validate_domain
        with self.db.transaction(write=False) as c:
            self.current(c,context,action)
            a=Artifacts(self.db,c)
            if a.get(context.workspace_id,'catalog_release',catalog.object_id,CatalogRelease)!=catalog:
                raise StateError('stale_catalog')
            visible=[];columns=set();dimensions=set()
            for metric in catalog.metrics:
                contract=a.get(context.workspace_id,'contract_record',metric.contract_id,ContractRecord)
                proposal=RequestProposal(**envelope('request_proposal',new_id('projection'),context.workspace_id),
                    intent='query',metric_ids=[metric.metric_id],dimension_ids=[],filters=[],time=None,
                    operator={'flow':'sum','snapshot':'period_end','row_count':'count'}[contract.family],display='table')
                try: scope=self.scope(c,context,proposal,catalog,action)
                except StateError as error:
                    if error.code in {'access_denied','unsupported_policy'}: continue
                    raise
                visible.append(metric);columns.update(scope.dependency_columns)
                for dimension in catalog.dimensions:
                    try:
                        scoped=self.scope(c,context,proposal.model_copy(update={'dimension_ids':[dimension.dimension_id]}),catalog,action)
                    except StateError as error:
                        if error.code in {'access_denied','unsupported_policy'}: continue
                        raise
                    dimensions.add(dimension.dimension_id);columns.update(scoped.dependency_columns)
            if not visible: raise StateError('access_denied')
            raw=catalog.model_dump(mode='json')
            raw.update(metrics=[v.model_dump(mode='json') for v in visible],
                contract_ids=[v.contract_id for v in visible],
                dimensions=[d.model_dump(mode='json') for d in catalog.dimensions if d.dimension_id in dimensions],
                allowed_metric_ids=sorted(v.metric_id for v in visible),
                allowed_dimension_ids=sorted(dimensions),allowed_column_ids=sorted(columns))
            projected=AuthorizedCatalog.model_validate(raw)
            validate_domain('AuthorizedCatalog',raw,{'CatalogRelease':catalog.model_dump(mode='json')})
            return Ok(kind='ok',value=projected)
    def assert_acl(self,c,context,acl,*,shell=False):
        self.current(c,context)
        if acl.workspace_id!=context.workspace_id or context.actor_id not in {acl.owner_actor_id,*acl.readers}:
            raise StateError('access_denied')
        # A document shell grants no result/row access. Caller must reauthorize every binding entry.
        if not shell and acl.authorization_fingerprint is not None and acl.owner_actor_id!=context.actor_id:
            raise StateError('stale_authorization')
