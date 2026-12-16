"""Real storage/workbench, synthetic state and a typed execution substitute. No real query claim."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from time import monotonic, sleep
from collections.abc import Callable
import json
from pydantic import TypeAdapter
from openbi.domain.contracts.roots import TimeQuestion, TimeOption
from openbi.domain.contracts.common import DateParam
from openbi.domain.contracts.auxiliary import Ok, Err, Unsupported, Denied, Clarified
from openbi.domain.contracts.roots import BoundParameter, OrderBy, CellQuality, Fact
from storage.fixtures import build_state
from openbi.domain.contracts import *
from openbi.domain.hashing import semantic_signature, bytes_hash, canonical_json
from openbi.storage import Artifacts, Jobs
from openbi.storage.repositories import envelope, new_id, now
from openbi.storage.errors import StateError
from openbi.observability.redaction import safe_error
from openbi.config.settings import RuntimeSettings
from openbi.models.gateway import ModelGateway
from openbi.models.compatible_http import CompatibleHTTP
from openbi.understanding.proposal import ProposalService
from openbi.application.service import RequestService, QueryServices
from openbi.application.jobs import evolve
from openbi.api.app import ApplicationDependencies, create_app
from openbi.presentation.bindings import present

TRACE=[]


class NeverCancelled:
    def is_cancelled(self): return False


class TypedQueries:
    """Implements the four frozen contract query protocols, returning declared synthetic cells."""
    def __init__(self, state):
        self.state = state
        self.executions = []
        self.plans = []
        self.proposals = []
        self.catalogs = {}
        self.barrier = None
        self.failure = None
        self.record_sink = None

    def plan(self, proposal: RequestProposal, catalog: AuthorizedCatalog, context: AccessContext,
             pins: VersionPins) -> PlanResult[PlanningOutput]:
        self.proposals.append(proposal)
        if len(proposal.metric_ids) != 1:
            return Unsupported(kind='unsupported', error=safe_error('unsupported_query_shape'))
        if proposal.operator not in {'sum','count','period_end'}:
            return Unsupported(kind='unsupported', error=safe_error('unsupported_operator'))
        if self.failure:
            return Denied(kind='denied', error=safe_error(self.failure)) if self.failure == 'access_denied' else \
                Err(kind='error', error=safe_error(self.failure))
        if proposal.time is None:
            # This fixture deliberately offers two real typed choices, neither chosen in advance.
            value = ClarificationSet(**envelope('clarification_set', new_id('clar'), context.workspace_id),
                request_id='pending', catalog_release_id=catalog.object_id, auth_version=context.auth_version,
                expires_at='2099-01-01T00:00:00Z', answered=[], questions=[TimeQuestion(
                    question_id=new_id('question'), slot='time', message_key='choose_time', options=[
                    TimeOption(option_id=new_id('option'), label='Synthetic day one', value=TimeWindow(
                        field_dimension_id='d_day', start='2026-09-29', end='2026-09-29', timezone='Asia/Shanghai')),
                    TimeOption(option_id=new_id('option'), label='Synthetic day two', value=TimeWindow(
                        field_dimension_id='d_day', start='2026-09-30', end='2026-09-30', timezone='Asia/Shanghai'))])])
            return Clarified(kind='clarification', value=value)
        identifier, query_id = new_id('plan'), new_id('query')
        plan = GovernedPlan(**envelope('governed_plan', identifier, context.workspace_id), request_id='pending',
            proposal_id=proposal.object_id, pins=pins, query_ids=[query_id], dependencies=[],
            contract_ids=[m.contract_id for m in catalog.metrics if m.metric_id in proposal.metric_ids],
            access_context_id=context.object_id, permit_id=None, guarantee_status='none')
        query = QueryIR(**envelope('query_ir', query_id, context.workspace_id), plan_id=identifier,
            source_snapshot_id=pins.source_snapshot_id, metric_id=proposal.metric_ids[0], operator=proposal.operator,
            dimension_ids=proposal.dimension_ids, filters=proposal.filters, time=proposal.time,
            order_by=[OrderBy(field_id=d,direction='asc') for d in proposal.dimension_ids],
            limit=1000, policy_context_id=context.object_id, coverage=None)
        with self.state.db.transaction(write=False) as c:
            a=Artifacts(self.state.db,c)
            snapshot=a.get(context.workspace_id,'source_snapshot',pins.source_snapshot_id,SourceSnapshot)
            contracts=[a.get(context.workspace_id,'contract_record',i,ContractRecord) for i in plan.contract_ids]
        fields={t.table_id+'.'+col.column_id:col.logical_type for t in snapshot.tables for col in t.columns}
        signature=semantic_signature([c.model_dump(mode='json') for c in contracts],
            [d.model_dump(mode='json') for d in catalog.dimensions], {}, fields)
        recipe=QueryRecipe(recipe_id=new_id('recipe'), document_query_id=query_id, proposal=proposal,
            initial_plan_id=identifier, initial_pins=pins, contract_ids=plan.contract_ids, semantic_signature=signature)
        self.plans.append(plan);self.catalogs[query_id]=catalog
        return Ok(kind='ok',value=PlanningOutput(plan=plan,queries=[query],recipes=[recipe]))

    def compile(self, ir: QueryIR, catalog: AuthorizedCatalog, scope: AuthorizedScope) -> ServiceResult[CompilationOutput]:
        plan=next(p for p in self.plans if p.object_id==ir.plan_id)
        bundle=ExecutionBundle(**envelope('execution_bundle',new_id('bundle'),ir.workspace_id),
            plan_id=ir.plan_id,query_id=ir.object_id,connection_id='conn1',dialect='duckdb',
            sql_template='SELECT ? AS value',parameters=[BoundParameter(name='start',value=DateParam(type='date',value=ir.time.start),origin='user')],
            pins=plan.pins,authorization_fingerprint=scope.fingerprint,ast_hash=bytes_hash(b'synthetic-ast'),
            timeout_ms=10000,max_rows=1000,probe_max_rows=1001,max_bytes=2097152)
        evidence=QueryEvidence(**envelope('query_evidence',new_id('evidence'),ir.workspace_id),
            query_id=ir.object_id,plan_id=ir.plan_id,metric_ids=[ir.metric_id],contract_ids=plan.contract_ids,
            pins=plan.pins,dialect='duckdb',sql_template=None,parameter_names=['start'],
            explanation_codes=['typed_test_substitute'],ast_hash=bundle.ast_hash,redacted=True)
        return Ok(kind='ok',value=CompilationOutput(bundle=bundle,evidence=evidence))

    def rebuild(self, recipe, catalog, context, pins):
        return self.plan(recipe.proposal, catalog, context, pins)

    def executor(self, job_id: str):
        parent=self
        class BoundExecutor:
            def execute(self,bundle: ExecutionBundle,current_context: AccessContext,
                        cancellation) -> ServiceResult[ExecutionOutput]:
                parent.executions.append(bundle)
                catalog=parent.catalogs[bundle.query_id]
                with parent.state.db.transaction(write=False) as c:
                    snapshot=Artifacts(parent.state.db,c).get(current_context.workspace_id,'source_snapshot',
                        bundle.pins.source_snapshot_id,SourceSnapshot)
                execution_id=new_id('exec')
                started=ExecutionRecord(execution_id=execution_id,job_id=job_id,query_id=bundle.query_id,
                    plan_id=bundle.plan_id,pins=bundle.pins,data_revision=snapshot.data_revision,
                    authorization_fingerprint=bundle.authorization_fingerprint,state='running',started_at=now(),
                    ended_at=None,result_id=None,error=None,observed_rows=0,materialized_rows=0,observed_bytes=0)
                if parent.record_sink:parent.record_sink(job_id,started)
                result=ResultEnvelope(**envelope('result_envelope',new_id('result'),current_context.workspace_id),
                    execution_id=execution_id,query_id=bundle.query_id,data_revision=snapshot.data_revision,
                    pins=bundle.pins,as_of=now(),columns=[ColumnSpec(field_id='value',label=catalog.metrics[0].label,
                    logical_type='decimal',nullable=True,unit='kWh')],rows=[['72.00']],row_count=1,
                    completeness=Completeness(status='complete',expected_entities=None,observed_entities=None,
                    missing_cells=0,reason_code=None),cell_quality=[CellQuality(row_index=0,field_id='value',status='complete')],
                    authorization_fingerprint=bundle.authorization_fingerprint)
                record=ExecutionRecord(execution_id=execution_id,job_id=job_id,query_id=bundle.query_id,
                    plan_id=bundle.plan_id,pins=bundle.pins,data_revision=snapshot.data_revision,
                    authorization_fingerprint=bundle.authorization_fingerprint,state='completed',started_at=now(),
                    ended_at=now(),result_id=result.object_id,error=None,observed_rows=1,materialized_rows=1,observed_bytes=100)
                if parent.barrier:parent.barrier.hold()
                if cancellation.is_cancelled():
                    if parent.record_sink:parent.record_sink(job_id,evolve(started,state='cancelled',ended_at=now()))
                    return Err(kind='error',error=safe_error('query_timeout'))
                return Ok(kind='ok',value=ExecutionOutput(record=record,result=result))
        return BoundExecutor()

    def build_facts(self,result: ResultEnvelope) -> ServiceResult[FactSet]:
        facts=[Fact(fact_id=new_id('fact'),kind='scalar',row_index=0,field_id='value',value=result.rows[0][0],unit='kWh')]
        return Ok(kind='ok',value=FactSet(**envelope('fact_set',new_id('facts'),result.workspace_id),
                                         result_id=result.object_id,completeness=result.completeness,facts=facts))


class Harness:
    def __init__(self, root, *, spy=None, mode='offline', key='synthetic-key', attempts=2, adapter=None):
        self.state=build_state(root)
        self.queries=TypedQueries(self.state)
        settings=RuntimeSettings.defaults(str(self.state.db.data_dir),[str(Path(root))]).to_mapping()
        settings['mode']=mode
        settings['model']['max_attempts']=attempts
        settings['model']['providers']=[dict(provider_id='provider',base_url='https://model.invalid/v1',
            model='frozen-model',auth='bearer',secret_ref='model_key')]
        self.settings=RuntimeSettings.from_mapping(settings)
        self.gateway=ModelGateway(self.settings.model,lambda ref:key,
            adapter=adapter or CompatibleHTTP(transport=spy.transport if spy else None))
        self.proposals=ProposalService(self.gateway,{'scenario':self.state.proposal})
        self.presentation_calls=0
        def presentation(*args):
            self.presentation_calls+=1
            return present(*args)
        self.service=RequestService(self.state.db,self.state.auth,self.settings,
            QueryServices(self.queries,self.queries,self.queries.executor,self.queries),self.proposals,presenter=presentation)
        self.queries.record_sink=lambda job_id,record:self.service.record_execution(self.context,job_id,record)
        self.started=False

    @property
    def context(self):return self.state.context

    @property
    def catalog(self):return self.state.auth.authorized_catalog(self.context,self.state.catalog).value

    def start(self):
        self.service.start();self.started=True

    def close(self):
        if self.queries.barrier:self.queries.barrier.release()
        if self.started:self.service.close()
        self.state.db.close()

    def submission(self, *, mode='structured', output='both', proposal=None, text='Synthetic request'):
        payload={'proposal':(proposal or self.state.proposal).model_dump(mode='json')} if mode=='structured' else \
            {'scenario_id':'scenario'} if mode=='offline_scenario' else {'text':text,'provider_id':'provider'}
        return TypeAdapter(RequestSubmission).validate_python({**envelope('request_submission','client_req','w_demo'),
                'mode':mode,'payload':payload,'locale':'zh-CN','output_mode':output})

    def wait(self,job_id,*,states=('completed','failed','cancelled','interrupted','waiting_clarification')):
        deadline=monotonic()+30
        while monotonic()<deadline:
            with self.state.db.transaction(write=False) as c:job=Jobs(self.state.db,c).get('w_demo',job_id)
            if job.state in states:return job
            sleep(.01)
        raise AssertionError('job did not reach an expected state')

    def app(self):
        return create_app(settings=self.settings,dependencies=ApplicationDependencies(self.service,self.state.sessions,
            self.state.versions,self.state.bindings))

    def attempts(self,job_id,*,include_reservations=False):
        from openbi.storage import models as m
        from sqlalchemy import select
        with self.state.db.transaction(write=False) as c:
            a=Artifacts(self.state.db,c)
            values=[a.get('w_demo','model_attempt',identifier,ModelAttempt) for identifier in c.execute(
                select(m.artifacts.c.artifact_id).where(m.artifacts.c.kind=='model_attempt')).scalars()]
        return sorted([a for a in values if a.job_id==job_id and
            (include_reservations or a.outcome!='reserved')],key=lambda a:a.ordinal)


@contextmanager
def harness(root, **kwargs):
    value=Harness(root,**kwargs)
    try:yield value
    finally:
        TRACE.append({'repository':'real storage','presentation':'real workbench',
            'query_dependency':'typed execution substitute','planner_calls':len(value.queries.proposals),
            'execution_calls':len(value.queries.executions),'presentation_calls':value.presentation_calls})
        value.close()


def proposal_content(proposal):
    return json.dumps({k:v for k,v in proposal.model_dump(mode='json').items()
        if k not in {'schema_version','object_id','workspace_id','provenance'}},ensure_ascii=False)
