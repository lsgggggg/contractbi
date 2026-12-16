"""All-or-nothing document/recipe/binding/job/event commits and number answers."""
import base64
from sqlalchemy import select, insert, update, func
from openbi.domain.contracts import (DocumentVersion, DashboardDocument, QueryRecipe, GovernedPlan,
    ResultEnvelope, FactSet, CatalogRelease, AccessContext, ArtifactACL, CommitReceipt,
    CursorPage, VersionSummary, Ok, QueryIR, ExecutionRecord, TerminalCommit, RunBinding)
from openbi.domain.hashing import content_hash
from openbi.domain.semantics import validate_domain, validate_facts
from openbi.storage.repositories import (Artifacts, Recipes, Jobs, envelope, now, json_bytes, auxiliary)
from openbi.storage import models as m
from openbi.storage.errors import StateError, service
from .run_bindings import BindingService, get_head, proposal_for


def already_committed(db,c,terminal):
    current=Jobs(db,c).get(terminal.terminal.workspace_id,terminal.job_id)
    if current.state in {'completed','failed','cancelled','interrupted'}:
        events=Jobs(db,c).events(current.workspace_id,current.object_id,current.last_seq-1)
        if current!=terminal.terminal or events!=[terminal.event]: raise StateError('version_conflict')
        return CommitReceipt(job_id=current.object_id,version_id=current.outputs.version_id,
                   run_binding_id=current.outputs.run_binding_id,committed_seq=current.last_seq)
    return None


def finish(db,c,terminal,version_id,binding_id,actor,*,presentation_copy=False):
    job=terminal.terminal
    old=Jobs(db,c).get(job.workspace_id,terminal.job_id)
    row=Jobs(db,c).row(job.workspace_id,terminal.job_id)
    if old.state!=terminal.expected_job_state or terminal.job_id!=job.object_id or row['actor_id']!=actor:
        raise StateError('version_conflict')
    if (job.outputs.version_id!=version_id or job.outputs.run_binding_id!=binding_id or
        terminal.event.stage!='terminal' or terminal.event.artifact_ref not in {version_id,job.outputs.fact_set_id,None}):
        raise StateError('invalid_bindings')
    a=Artifacts(db,c)
    if job.state=='completed' and job.outcome=='answered':
        plan=a.get(job.workspace_id,'governed_plan',job.outputs.plan_id,GovernedPlan)
        if not presentation_copy and plan.request_id!=job.request_id: raise StateError('invalid_bindings')
        for rid in job.outputs.result_ids:
            result=a.get(job.workspace_id,'result_envelope',rid,ResultEnvelope)
            execution=a.get(job.workspace_id,'execution_record',result.execution_id,ExecutionRecord)
            if (not presentation_copy and execution.job_id!=job.object_id) or execution.plan_id!=plan.object_id:
                raise StateError('invalid_bindings')
        if presentation_copy:
            for rid in job.outputs.result_ids:
                execution=a.get(job.workspace_id,'execution_record',a.get(job.workspace_id,'result_envelope',rid,ResultEnvelope).execution_id,ExecutionRecord)
                if Jobs(db,c).get(job.workspace_id,execution.job_id).state!='completed':raise StateError('invalid_bindings')
        fact=a.get(job.workspace_id,'fact_set',job.outputs.fact_set_id,FactSet)
        if fact.result_id not in job.outputs.result_ids: raise StateError('invalid_bindings')
    Jobs(db,c).advance(job,terminal.event)
    from openbi.storage.references import ReferenceResolver
    ReferenceResolver(db,c).check(job)
    ReferenceResolver(db,c).check(terminal.event)
    return CommitReceipt(job_id=job.object_id,version_id=version_id,run_binding_id=binding_id,committed_seq=job.last_seq)

class VersionService:
    def __init__(self,database,authorizer):
        self.db,self.auth=database,authorizer
        self.bindings=BindingService(database,authorizer)
    @service
    def commit_version(self,base,document: DashboardDocument,recipes: list[QueryRecipe],acl: ArtifactACL,
                       job_terminal: TerminalCommit,binding: RunBinding):
        with self.db.transaction() as c:
            receipt=self._commit_version(c,base,document,recipes,acl,job_terminal,binding)
        return Ok(kind='ok',value=receipt)
    def _commit_version(self,c,base,document: DashboardDocument,recipes: list[QueryRecipe],
                        acl: ArtifactACL,job_terminal: TerminalCommit,binding: RunBinding) -> CommitReceipt:
        retry=already_committed(self.db,c,job_terminal)
        if retry: return retry
        a=Artifacts(self.db,c)
        job=job_terminal.terminal
        if (document.workspace_id!=binding.workspace_id or acl.workspace_id!=binding.workspace_id or
            document.object_id!=binding.dashboard_id or job.workspace_id!=binding.workspace_id or
            job.outputs.document_id!=document.object_id or job.outputs.version_id!=binding.version_id or
            job.outputs.run_binding_id!=binding.binding_id or job.object_id!=binding.job_id or
            job.state!='completed' or job.outcome!='answered' or binding.revision!=1 or binding.base_binding_revision!=0):
            raise StateError('invalid_bindings')
        plan=a.get(binding.workspace_id,'governed_plan',binding.entries[0].plan_id,GovernedPlan)
        context=a.get(binding.workspace_id,'access_context',plan.access_context_id,AccessContext)
        if context.actor_id!=binding.actor_id: raise StateError('access_denied')
        self.auth.current(c,context)
        if acl.owner_actor_id!=binding.actor_id and base is None: raise StateError('access_denied')
        if acl.authorization_fingerprint!=binding.authorization_fingerprint:
            raise StateError('invalid_bindings')
        row=c.execute(select(m.dashboards).where(m.dashboards.c.workspace_id==binding.workspace_id,
                    m.dashboards.c.dashboard_id==binding.dashboard_id)).mappings().first()
        parent=None
        if base is None:
            if row or binding.mode!='create': raise StateError('version_conflict')
            ordinal=1;change='create'
        else:
            if row is None or row['head_version_id']!=base: raise StateError('version_conflict')
            parent=a.get(binding.workspace_id,'document_version',base,DocumentVersion)
            self.auth.assert_acl(c,context,a.acl(binding.workspace_id,'document_version',base),shell=True)
            if (document.query_ids!=parent.document_snapshot.query_ids or
                document.catalog_release_id!=parent.document_snapshot.catalog_release_id or
                document.renderer_version!=parent.document_snapshot.renderer_version or
                document.locale!=parent.document_snapshot.locale or binding.mode!='presentation_copy'):
                raise StateError('invalid_bindings')
            old_head=get_head(row,base,context.actor_id)
            if not old_head: raise StateError('stale_authorization')
            from openbi.domain.contracts import RunBinding
            prior=a.get(binding.workspace_id,'run_binding',old_head.binding_id,RunBinding)
            self.bindings.validate(c,prior,parent,context,action='edit')
            if binding.entries!=prior.entries: raise StateError('invalid_bindings')
            if {r.recipe_id for r in recipes}!={e.recipe_id for e in prior.entries}: raise StateError('invalid_bindings')
            if [w.widget_id for w in document.widgets]!=[w.widget_id for w in parent.document_snapshot.widgets]:
                raise StateError('invalid_bindings')
            changed=[w for w,old in zip(document.widgets,parent.document_snapshot.widgets) if w.type!=old.type]
            if any(w.type not in ('table', 'bar', 'line') for w in changed): raise StateError('unsupported_display')
            ordinal=c.execute(select(func.max(m.document_versions.c.ordinal)).where(
                m.document_versions.c.workspace_id==binding.workspace_id,
                m.document_versions.c.dashboard_id==binding.dashboard_id)).scalar_one()+1
            change='switch_table' if any(w.type == 'table' for w in changed) else 'restyle'
        if not recipes or {e.recipe_id for e in binding.entries}!={r.recipe_id for r in recipes}:
            raise StateError('invalid_bindings')
        for recipe in recipes:
            if recipe.proposal.workspace_id!=binding.workspace_id: raise StateError('invalid_bindings')
            Recipes(self.db,c).put(binding.workspace_id,recipe,acl)
        data=dict(**envelope('document_version',binding.version_id,binding.workspace_id),dashboard_id=binding.dashboard_id,
            parent_version_id=base,base_version_id=base,document_snapshot=document.model_dump(mode='json'),
            recipe_plan_ids=sorted({r.initial_plan_id for r in recipes}),created_by=context.actor_id,
            created_at=binding.created_at,change_kind=change,content_hash='sha256:'+'0'*64)
        data['content_hash']=content_hash('document_version',data)
        version=DocumentVersion.model_validate(data)
        validate_domain('DocumentVersion',data)
        self.bindings.validate(c,binding,version,context)
        a.put(version,acl)
        c.execute(insert(m.document_versions).values(workspace_id=binding.workspace_id,version_id=binding.version_id,
            dashboard_id=binding.dashboard_id,kind='document_version',ordinal=ordinal,acl=json_bytes(acl).decode()))
        if row is None:
            c.execute(insert(m.dashboards).values(workspace_id=binding.workspace_id,dashboard_id=binding.dashboard_id,
                head_version_id=binding.version_id,acl=json_bytes(acl).decode(),binding_heads='[]'))
        else:
            if c.execute(update(m.dashboards).where(m.dashboards.c.workspace_id==binding.workspace_id,
                 m.dashboards.c.dashboard_id==binding.dashboard_id,m.dashboards.c.head_version_id==base
                 ).values(head_version_id=binding.version_id)).rowcount!=1: raise StateError('version_conflict')
        run_acl=acl.model_copy(update={'readers':[],'owner_actor_id':binding.actor_id})
        a.put(auxiliary(binding,'run_binding',binding.binding_id,binding.workspace_id),run_acl)
        fresh=self.bindings.dashboard(c,binding.workspace_id,binding.dashboard_id)
        self.bindings.save_head(c,fresh,binding,0)
        from openbi.storage.references import ReferenceResolver
        resolver=ReferenceResolver(self.db,c)
        resolver.check(version,version=version)
        resolver.check(auxiliary(binding,'run_binding',binding.binding_id,binding.workspace_id),version=version)
        return finish(self.db,c,job_terminal,binding.version_id,binding.binding_id,binding.actor_id,presentation_copy=binding.mode=='presentation_copy')
    @service
    def commit_answer(self,plan,results,facts,acl,job_terminal):
        with self.db.transaction() as c:
            receipt=self._commit_answer(c,plan,results,facts,acl,job_terminal)
        return Ok(kind='ok',value=receipt)
    def _commit_answer(self,c,plan: GovernedPlan,results: list[ResultEnvelope],facts: list[FactSet],
                       acl: ArtifactACL,job_terminal: TerminalCommit) -> CommitReceipt:
        retry=already_committed(self.db,c,job_terminal)
        if retry:return retry
        a=Artifacts(self.db,c)
        context=a.get(plan.workspace_id,'access_context',plan.access_context_id,AccessContext)
        self.auth.current(c,context)
        if (context.actor_id!=acl.owner_actor_id or plan.workspace_id!=acl.workspace_id or
            job_terminal.terminal.outputs.plan_id!=plan.object_id or job_terminal.terminal.output_mode!='number' or
            job_terminal.terminal.outputs.result_ids!=[r.object_id for r in results] or not facts or
            job_terminal.terminal.outputs.fact_set_id!=facts[0].object_id): raise StateError('invalid_bindings')
        a.put(plan,acl)
        cat=a.get(plan.workspace_id,'catalog_release',plan.pins.catalog_release_id,CatalogRelease)
        for result in results:
            query=a.get(plan.workspace_id,'query_ir',result.query_id,QueryIR)
            scope=self.auth.scope(c,context,proposal_for(query),cat)
            if scope.fingerprint!=result.authorization_fingerprint or acl.authorization_fingerprint!=scope.fingerprint:
                raise StateError('stale_authorization')
            a.put(result,acl)
        for fact in facts:
            result=next((r for r in results if r.object_id==fact.result_id),None)
            if not result: raise StateError('invalid_bindings')
            validate_facts(fact.model_dump(mode='json'),result.model_dump(mode='json'))
            a.put(fact,acl)
        from openbi.storage.references import ReferenceResolver
        resolver=ReferenceResolver(self.db,c)
        for obj in [plan,*results,*facts]:resolver.check(obj)
        return finish(self.db,c,job_terminal,None,None,context.actor_id)
    @service
    def list_versions(self,dashboard_id,context,*,limit=20,cursor=None):
        if type(limit) is not int or not 1<=limit<=100: raise StateError('invalid_contract')
        after=0
        if cursor is not None:
            try:
                raw=base64.urlsafe_b64decode(cursor.encode()).decode().split('|')
                if len(raw)!=3 or raw[:2]!=[context.workspace_id,dashboard_id]: raise ValueError()
                after=int(raw[2])
                if after<1: raise ValueError()
            except (ValueError,UnicodeError): raise StateError('invalid_contract')
        with self.db.transaction(write=False) as c:
            row=self.bindings.dashboard(c,context.workspace_id,dashboard_id)
            a=Artifacts(self.db,c)
            self.auth.assert_acl(c,context,a.acl(context.workspace_id,'document_version',row['head_version_id']),shell=True)
            rows=list(c.execute(select(m.document_versions).where(m.document_versions.c.workspace_id==context.workspace_id,
                m.document_versions.c.dashboard_id==dashboard_id,m.document_versions.c.ordinal>after
                ).order_by(m.document_versions.c.ordinal).limit(limit+1)).mappings())
            values=[]
            for r in rows[:limit]:
                acl=ArtifactACL.model_validate_json(r['acl']);self.auth.assert_acl(c,context,acl,shell=True)
                version=a.get(context.workspace_id,'document_version',r['version_id'],DocumentVersion)
                values.append(VersionSummary(version_id=version.object_id,parent_version_id=version.parent_version_id,
                                  created_at=version.created_at,change_kind=version.change_kind))
            next_cursor=base64.urlsafe_b64encode((context.workspace_id+'|'+dashboard_id+'|'+str(rows[limit-1]['ordinal'])).encode()).decode() if len(rows)>limit else None
            return Ok(kind='ok',value=CursorPage(items=values,next_cursor=next_cursor))
