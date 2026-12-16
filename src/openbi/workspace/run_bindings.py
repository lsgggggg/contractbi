"""Actor/version binding heads are typed storage metadata, never a thirteenth table."""
from dataclasses import dataclass, asdict
from sqlalchemy import select, update
from openbi.domain.contracts import (RunBinding, DocumentVersion, QueryRecipe, QueryIR, ResultEnvelope,
    FactSet, QueryEvidence, ExecutionRecord, GovernedPlan, CatalogRelease, SourceSnapshot,
    RefreshStatus, DashboardReadView, RequestProposal, Ok, CommitReceipt, AccessContext, TerminalCommit)
from openbi.domain.hashing import parse_json
from openbi.domain.semantics import validate_domain, validate_result, validate_facts, validate_document
from openbi.storage.repositories import Artifacts, Jobs, Recipes, encode, auxiliary
from openbi.storage import models as m
from openbi.storage.errors import StateError, service, info

@dataclass(frozen=True)
class BindingHead:
    version_id: str
    actor_id: str
    binding_id: str
    revision: int
    auth_version: int
    fingerprint: str

def heads(raw: str) -> list[BindingHead]:
    values=parse_json(raw)
    if not isinstance(values,list): raise StateError('storage_unavailable')
    result=[BindingHead(**v) for v in values]
    if len({(h.version_id,h.actor_id) for h in result})!=len(result): raise StateError('storage_unavailable')
    return result

def get_head(row,version,actor):
    return next((h for h in heads(row['binding_heads']) if h.version_id==version and h.actor_id==actor),None)

def public_evidence(evidence: QueryEvidence):
    # This public surface has no physical-mapping grant; do not expose a SQL template.
    return evidence.model_copy(update={'sql_template':None,'redacted':True})

def proposal_for(query: QueryIR):
    from openbi.storage.repositories import envelope, new_id
    return RequestProposal(**envelope('request_proposal',new_id('read_proposal'),query.workspace_id),intent='query',
        metric_ids=[query.metric_id],dimension_ids=query.dimension_ids,filters=query.filters,time=query.time,
        operator=query.operator,display='table')

class BindingService:
    def __init__(self,database,authorizer): self.db,self.auth=database,authorizer
    def dashboard(self,c,workspace,dashboard):
        row=c.execute(select(m.dashboards).where(m.dashboards.c.workspace_id==workspace,
                         m.dashboards.c.dashboard_id==dashboard)).mappings().first()
        if row is None: raise StateError('access_denied')
        return row
    def validate(self,c,binding: RunBinding,version: DocumentVersion,context,*,action='query'):
        a=Artifacts(self.db,c)
        validate_domain('RunBinding',binding.model_dump(mode='json'),{'DocumentVersion':version.model_dump(mode='json')})
        if (context.workspace_id!=binding.workspace_id or binding.actor_id!=context.actor_id or
            binding.auth_version!=context.auth_version): raise StateError('stale_authorization')
        self.auth.current(c,context)
        widgets={w.widget_id:w for w in version.document_snapshot.widgets}
        for entry in binding.entries:
            recipe=a.get(binding.workspace_id,'query_recipe',entry.recipe_id,QueryRecipe)
            query=a.get(binding.workspace_id,'query_ir',entry.query_id,QueryIR)
            plan=a.get(binding.workspace_id,'governed_plan',entry.plan_id,GovernedPlan)
            execution=a.get(binding.workspace_id,'execution_record',entry.execution_id,ExecutionRecord)
            result=a.get(binding.workspace_id,'result_envelope',entry.result_id,ResultEnvelope)
            facts=a.get(binding.workspace_id,'fact_set',entry.fact_set_id,FactSet)
            evidence=a.get(binding.workspace_id,'query_evidence',entry.evidence_id,QueryEvidence)
            cat=a.get(binding.workspace_id,'catalog_release',entry.pins.catalog_release_id,CatalogRelease)
            snapshot=a.get(binding.workspace_id,'source_snapshot',entry.pins.source_snapshot_id,SourceSnapshot)
            if (recipe.document_query_id!=entry.document_query_id or widgets[entry.widget_id].query_id!=entry.document_query_id or
                query.plan_id!=entry.plan_id or query.source_snapshot_id!=snapshot.object_id or query.object_id not in plan.query_ids or
                plan.pins!=entry.pins or execution.state!='completed' or execution.result_id!=entry.result_id or
                execution.plan_id!=entry.plan_id or execution.query_id!=entry.query_id or execution.pins!=entry.pins or
                execution.data_revision!=entry.data_revision or result.execution_id!=entry.execution_id or
                result.query_id!=entry.query_id or result.pins!=entry.pins or result.data_revision!=entry.data_revision or
                facts.result_id!=entry.result_id or evidence.query_id!=entry.query_id or evidence.plan_id!=entry.plan_id or
                evidence.pins!=entry.pins or snapshot.data_revision!=entry.data_revision or cat.source_snapshot_id!=snapshot.object_id or
                result.authorization_fingerprint!=binding.authorization_fingerprint or
                execution.authorization_fingerprint!=binding.authorization_fingerprint):
                raise StateError('invalid_bindings')
            scope=self.auth.scope(c,context,proposal_for(query),cat)
            if scope.fingerprint!=binding.authorization_fingerprint: raise StateError('stale_authorization')
            if action!='query': self.auth.scope(c,context,proposal_for(query),cat,action)
            validate_result(result.model_dump(mode='json'))
            validate_facts(facts.model_dump(mode='json'),result.model_dump(mode='json'))
            # Validate each widget against its explicit current execution, never the old query anchor.
            doc=version.document_snapshot.model_dump(mode='json')
            doc['widgets']=[widgets[entry.widget_id].model_dump(mode='json')]
            validate_document(doc,result.model_dump(mode='json'))
        return True
    def save_head(self,c,row,binding,expected_revision):
        old=get_head(row,binding.version_id,binding.actor_id)
        revision=old.revision if old else 0
        if expected_revision!=revision or binding.base_binding_revision!=revision or binding.revision!=revision+1:
            raise StateError('run_binding_conflict')
        new=BindingHead(binding.version_id,binding.actor_id,binding.binding_id,binding.revision,
                         binding.auth_version,binding.authorization_fingerprint)
        entries=[h for h in heads(row['binding_heads']) if (h.version_id,h.actor_id)!=(new.version_id,new.actor_id)]+[new]
        updated=encode([asdict(h) for h in sorted(entries,key=lambda x:(x.version_id,x.actor_id))])
        count=c.execute(update(m.dashboards).where(m.dashboards.c.workspace_id==binding.workspace_id,
            m.dashboards.c.dashboard_id==binding.dashboard_id,m.dashboards.c.binding_heads==row['binding_heads']
            ).values(binding_heads=updated)).rowcount
        if count!=1: raise StateError('run_binding_conflict')
    @service
    def publish_run(self,binding,expected_binding_revision,context,job_terminal):
        with self.db.transaction() as c:
            receipt=self._publish_run(c,binding,expected_binding_revision,context,job_terminal)
        return Ok(kind='ok',value=receipt)
    def _publish_run(self,c,binding: RunBinding,expected_binding_revision: int,
                     context: AccessContext,job_terminal: TerminalCommit) -> CommitReceipt:
        from .versions import finish, already_committed
        retry=already_committed(self.db,c,job_terminal)
        if retry: return retry
        row=self.dashboard(c,binding.workspace_id,binding.dashboard_id)
        if row['head_version_id']!=binding.version_id: raise StateError('version_conflict')
        a=Artifacts(self.db,c)
        version=a.get(binding.workspace_id,'document_version',binding.version_id,DocumentVersion)
        self.auth.assert_acl(c,context,a.acl(binding.workspace_id,'document_version',binding.version_id),shell=True)
        self.validate(c,binding,version,context)
        job=Jobs(self.db,c).row(binding.workspace_id,binding.job_id)
        if job['actor_id']!=binding.actor_id or job['version_id']!=binding.version_id or job['target_id']!=binding.dashboard_id:
            raise StateError('invalid_bindings')
        acl=a.acl(binding.workspace_id,'document_version',binding.version_id)
        run_acl=acl.model_copy(update={'owner_actor_id':binding.actor_id,'readers':[],
                                     'authorization_fingerprint':binding.authorization_fingerprint})
        a.put(auxiliary(binding,'run_binding',binding.binding_id,binding.workspace_id),run_acl)
        self.save_head(c,row,binding,expected_binding_revision)
        from openbi.storage.references import ReferenceResolver
        ReferenceResolver(self.db,c).check(auxiliary(binding,'run_binding',binding.binding_id,binding.workspace_id),version=version)
        receipt=finish(self.db,c,job_terminal,binding.version_id,binding.binding_id,binding.actor_id)
        return receipt
    @service
    def read_view(self,dashboard_id,context,version_id=None):
        with self.db.transaction(write=False) as c:
            row=self.dashboard(c,context.workspace_id,dashboard_id)
            vid=version_id or row['head_version_id']
            a=Artifacts(self.db,c)
            version=a.get(context.workspace_id,'document_version',vid,DocumentVersion)
            if version.dashboard_id!=dashboard_id: raise StateError('access_denied')
            self.auth.assert_acl(c,context,a.acl(context.workspace_id,'document_version',vid),shell=True)
            head=get_head(row,vid,context.actor_id)
            binding=None;results=[];facts=[];evidence=[]
            state='never_run';error=None
            if head:
                try:
                    candidate=a.get(context.workspace_id,'run_binding',head.binding_id,RunBinding)
                    if (candidate.revision!=head.revision or candidate.auth_version!=head.auth_version or
                        candidate.authorization_fingerprint!=head.fingerprint): raise StateError('storage_unavailable')
                    self.validate(c,candidate,version,context,action='read')
                    binding=candidate
                    results=list({e.result_id:a.get(context.workspace_id,'result_envelope',e.result_id,ResultEnvelope) for e in binding.entries}.values())
                    facts=list({e.fact_set_id:a.get(context.workspace_id,'fact_set',e.fact_set_id,FactSet) for e in binding.entries}.values())
                    evidence=list({e.evidence_id:public_evidence(a.get(context.workspace_id,'query_evidence',e.evidence_id,QueryEvidence)) for e in binding.entries}.values())
                    state='ready'
                except StateError as e:
                    if e.code not in {'access_denied','stale_authorization','stale_catalog','stale_source'}: raise
                    state='denied' if e.code=='access_denied' else 'stale';error=info(e.code)
            jobs=c.execute(select(m.jobs).where(m.jobs.c.workspace_id==context.workspace_id,
                m.jobs.c.actor_id==context.actor_id,m.jobs.c.operation=='refresh',m.jobs.c.target_id==dashboard_id,
                m.jobs.c.version_id==vid).order_by(m.jobs.c.accepted_no.desc()).limit(1)).mappings().first()
            job_id=None
            if jobs:
                job=Jobs(self.db,c).get(context.workspace_id,jobs['job_id']);job_id=job.object_id
                if job.state in {'created','running'}: state='running'
                elif job.state in {'failed','cancelled','interrupted'} and state not in {'stale','denied'}:
                    state='failed';error=job.error
            return Ok(kind='ok',value=DashboardReadView(version=version,binding=binding,
                binding_revision=head.revision if head else 0,refresh=RefreshStatus(state=state,job_id=job_id,error=error),
                results=results,facts=facts,evidence=evidence))
