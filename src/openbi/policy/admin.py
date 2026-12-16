"""Policy publication checks the old admin policy and CAS under the shared barrier."""
from sqlalchemy import select, update
from openbi.domain.contracts import PolicyPublishInput, PolicyRelease, PolicyReceipt, ArtifactACL, Ok
from openbi.domain.hashing import content_hash
from openbi.domain.semantics import validate_domain
from openbi.storage import models as m
from openbi.storage.repositories import Artifacts, Workspaces
from openbi.storage.errors import StateError, service
from .authorize import row_range

class PolicyService:
    def __init__(self,database,authorizer): self.db,self.auth=database,authorizer
    def validate(self,c,policy):
        workspace=Workspaces(c).get(policy.workspace_id)
        if policy.synthetic_only != (workspace.kind=='synthetic_demo'): raise StateError('unsupported_policy')
        a=Artifacts(self.db,c)
        graph=a.graph(policy.workspace_id)
        metrics={o['metric_id'] for o in graph if o.get('schema_version')=='openbi/contract_record/v1'}
        columns={col['column_id'] for o in graph if o.get('schema_version')=='openbi/source_snapshot/v1'
                                    for table in o['tables'] for col in table['columns']}
        dimensions={d['dimension_id'] for o in graph for d in
                    (o.get('dimensions',[]) if o.get('schema_version')=='openbi/catalog_release/v1' else
                     o.get('payload',{}).get('dimensions',[]) if o.get('record_type')=='catalog_draft' else [])}
        for entry in policy.grants+policy.denies:
            if 'admin' in entry.actions and (entry.actions!=['admin'] or entry.metric_ids or entry.column_ids or entry.row_filters):
                raise StateError('unsupported_policy')
            if not set(entry.metric_ids)<=metrics or not set(entry.column_ids)<=columns:
                raise StateError('unsupported_policy')
            if any(p.dimension_id not in dimensions for p in entry.row_filters): raise StateError('unsupported_policy')
            row_range(entry.row_filters)
        # Do not accept policies whose OR/complement cannot be normalized for a stored catalog.
        catalogs=[a.get(policy.workspace_id,'catalog_release',o['object_id']) for o in graph
                  if o.get('schema_version')=='openbi/catalog_release/v1' and o['status']=='published']
        from .authorize import normalize_rows
        for actor in {e.actor_id for e in policy.grants+policy.denies}:
            for action in ('read','query','edit'):
                entries=[g for g in policy.grants if g.actor_id==actor and action in g.actions and g.metric_ids and g.column_ids]
                for metric in {x for g in entries for x in g.metric_ids}:
                    candidates=[g for g in entries if metric in g.metric_ids]
                    for deps in {tuple(sorted(g.column_ids)) for g in candidates}:
                        grants=[g for g in candidates if set(deps)<=set(g.column_ids)]
                        denies=[d for d in policy.denies if d.actor_id==actor and action in d.actions and
                                (metric in d.metric_ids or set(deps)&set(d.column_ids))]
                        if not catalogs:
                            from .authorize import union
                            union([row_range(g.row_filters) for g in grants])
                            if any(d.row_filters for d in denies): raise StateError('unsupported_policy')
                        else:
                            for cat in catalogs:
                                try: normalize_rows(grants,denies,cat,set(deps))
                                except StateError as e:
                                    if e.code!='access_denied': raise
    @service
    def publish_policy(self,request: PolicyPublishInput,context):
        with self.db.transaction() as c:
            self.auth.current(c,context,'admin')
            old=self.auth.policy(c,context.workspace_id)
            if request.base_policy_version!=old.version: raise StateError('version_conflict')
            policy=request.policy
            if policy.workspace_id!=context.workspace_id or policy.version!=old.version+1:
                raise StateError('version_conflict')
            data=policy.model_dump(mode='json')
            if data['content_hash']!=content_hash('policy_release',data): raise StateError('invalid_contract')
            # Normalize only Schema-declared sets. Recompute on the canonical form.
            for part in ('grants','denies'):
                for entry in data[part]:
                    for key in ('actions','metric_ids','column_ids'): entry[key]=sorted(set(entry[key]))
            data['content_hash']=content_hash('policy_release',data)
            policy=PolicyRelease.model_validate(data)
            validate_domain('PolicyRelease',data)
            self.validate(c,policy)
            acl=ArtifactACL(workspace_id=context.workspace_id,owner_actor_id=Workspaces(c).get(context.workspace_id).owner_actor_id,
                            readers=[],required_metric_ids=[],required_column_ids=[],authorization_fingerprint=None)
            Artifacts(self.db,c).put(policy,acl)
            c.execute(update(m.workspaces).where(m.workspaces.c.workspace_id==context.workspace_id,
              m.workspaces.c.policy_version==old.version).values(policy_version=policy.version))
            def signatures(p):
                actors={e.actor_id for e in p.grants+p.denies}
                return {actor:([e.model_dump(mode='json') for e in p.grants if e.actor_id==actor],
                                [e.model_dump(mode='json') for e in p.denies if e.actor_id==actor]) for actor in actors}
            before,after=signatures(old),signatures(policy)
            affected=sorted(actor for actor in before.keys()|after.keys() if before.get(actor)!=after.get(actor))
            if affected:
                c.execute(update(m.sessions).where(m.sessions.c.actor_id.in_(affected),
                    (m.sessions.c.workspace_id==context.workspace_id)|(m.sessions.c.workspace_id.is_(None))).values(
                         auth_version=m.sessions.c.auth_version+1))
            return Ok(kind='ok',value=PolicyReceipt(policy_release_id=policy.object_id,
                       policy_version=policy.version,affected_actor_ids=affected))
