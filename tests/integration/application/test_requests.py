"""Real storage persistence and workbench presentation; execution is a typed test substitute."""
import asyncio
import json
from time import sleep
import pytest
from sqlalchemy import select, func
from openbi.domain.contracts import ClarificationAnswer, RefreshRequest, JobSnapshot, ResultEnvelope, FactSet, ExecutionRecord
from openbi.domain.contracts.roots import Answer
from openbi.domain.hashing import canonical_json, bytes_hash
from openbi.storage import Artifacts, Jobs
from openbi.storage import models as m
from openbi.storage.errors import StateError
from openbi.application.jobs import evolve
from openbi.observability.events import event_stream
from application.barriers import Barrier
from application.gateway_spy import GatewaySpy, completion
from application_state import harness, proposal_content


def submit(h,output='both',**kwargs):
    h.start();job=h.service.submit(h.context,h.submission(output=output,**kwargs),'request_key')
    terminal=h.wait(job.object_id)
    assert terminal.state=='completed' and terminal.outcome=='answered',terminal
    return terminal


def check_graph(h,job):
    outputs=job.outputs
    assert len(outputs.result_ids)==1 and outputs.plan_id and outputs.fact_set_id
    with h.state.db.transaction(write=False) as c:
        artifacts=Artifacts(h.state.db,c)
        result=artifacts.get('w_demo','result_envelope',outputs.result_ids[0],ResultEnvelope)
        facts=artifacts.get('w_demo','fact_set',outputs.fact_set_id,FactSet)
        assert result.rows==[['72.00']] and facts.result_id==result.object_id
        assert facts.facts[0].value==result.rows[0][0]
    assert job.budget.attempts_used==0 and len(h.queries.executions)==1


def test_number_typed_query(tmp_path):
    with harness(tmp_path) as h:
        job=submit(h,'number');check_graph(h,job)
        assert job.outputs.version_id is None and job.outputs.run_binding_id is None


def test_dashboard_typed_query(tmp_path):
    with harness(tmp_path) as h:
        job=submit(h,'dashboard');check_graph(h,job)
        view=h.state.bindings.read_view(job.outputs.document_id,h.context)
        assert view.kind=='ok' and view.value.version.object_id==job.outputs.version_id
        assert view.value.binding.binding_id==job.outputs.run_binding_id


def test_both_typed_query(tmp_path):
    from fastapi.testclient import TestClient
    with harness(tmp_path) as h:
        origin='http://'+h.settings.host+':'+str(h.settings.port)
        credentials=h.state.secrets.get(h.state.owner_sid)
        with TestClient(h.app(),base_url=origin) as client:
            client.cookies.set('openbi_session',credentials.cookie_token)
            headers={'Origin':origin,'X-CSRF-Token':credentials.csrf_token,'Idempotency-Key':'http_key'}
            response=client.post('/api/v1/workspaces/w_demo/requests',json=h.submission().model_dump(mode='json'),headers=headers)
            assert response.status_code==202,response.text
            job=h.wait(response.json()['object_id']);check_graph(h,job)
            assert job.outputs.version_id and job.outputs.document_id and job.outputs.run_binding_id
            read=client.get('/api/v1/workspaces/w_demo/jobs/'+job.object_id)
            assert read.status_code==200 and read.json()==job.model_dump(mode='json')
            events=client.get('/api/v1/workspaces/w_demo/jobs/'+job.object_id+'/events',headers={'Last-Event-ID':str(job.last_seq-1)})
            assert events.status_code==200 and events.text.startswith('id: '+str(job.last_seq))
            rejected=client.post('/api/v1/workspaces/w_demo/requests',json=h.submission().model_dump(mode='json'),headers={'Origin':origin,'Idempotency-Key':'unsafe'})
            assert rejected.status_code==403
            schema=client.app.openapi()
            assert schema['paths']['/api/v1/workspaces/{workspace_id}/requests']['post']['responses']['202']
            assert client.get('/openapi.json').status_code==404 and client.get('/docs').status_code==404
            client.cookies.set('openbi_session',h.state.secrets.get(h.state.reader_sid).cookie_token)
            assert client.get('/api/v1/workspaces/w_demo/jobs/'+job.object_id).status_code==404
            client.cookies.set('openbi_session',credentials.cookie_token)
            class UnavailableRoot:
                def verify(self):raise StateError('unsafe_data_dir')
            h.service.root_guard=UnavailableRoot()
            fault=client.post('/api/v1/workspaces/w_demo/requests',json=h.submission().model_dump(mode='json'),headers={**headers,'Idempotency-Key':'root_failure'})
            assert fault.status_code==503 and fault.json()['error']['code']=='unsafe_data_dir'
            assert client.get('/health/ready').status_code==503


def test_idempotent_same_body(tmp_path):
    with harness(tmp_path) as h:
        job=submit(h)
        replay=h.service.submit(h.context,h.submission(),'request_key')
        assert replay==job and len(h.queries.executions)==1


def test_idempotent_conflict(tmp_path):
    with harness(tmp_path) as h:
        job=submit(h)
        with pytest.raises(StateError,match='idempotency_conflict'):
            h.service.submit(h.context,h.submission(output='number'),'request_key')
        assert h.service.get(h.context,job.object_id)==job and len(h.queries.executions)==1


def refresh_body(job,revision=1):
    return RefreshRequest(base_version_id=job.outputs.version_id,expected_binding_revision=revision,target={'kind':'same_snapshot'})


def test_operation_scope(tmp_path):
    from openbi.domain.contracts import EditProposal
    from openbi.storage.repositories import envelope
    with harness(tmp_path) as h:
        job=submit(h)
        # Identical key is separate for cancellation, refresh and presentation edit.
        assert h.service.cancel(h.context,job.object_id,'request_key')==job
        request=refresh_body(job)
        refresh=h.service.refresh(h.context,job.outputs.document_id,request,'request_key')
        refreshed=h.wait(refresh.object_id)
        assert refreshed.state=='completed',refreshed
        assert h.service.refresh(h.context,job.outputs.document_id,request,'request_key')==refreshed
        edit=EditProposal(**envelope('edit_proposal','edit_test','w_demo'),dashboard_id=job.outputs.document_id,
            base_version_id=job.outputs.version_id,
            target_widget_id=h.state.bindings.read_view(job.outputs.document_id,h.context).value.version.document_snapshot.widgets[0].widget_id,
            action={'kind':'restyle','title':'Synthetic revised title'})
        edited=h.service.edit(h.context,job.outputs.document_id,edit,'request_key')
        final=h.wait(edited.object_id)
        assert final.state=='completed',final
        assert len({job.object_id,refresh.object_id,edited.object_id})==3
        assert len(h.queries.executions)==2
        assert h.service.edit(h.context,job.outputs.document_id,edit,'request_key')==final


def waiting(h):
    h.start();proposal=evolve(h.state.proposal,object_id='prop_missing_time',time=None)
    job=h.service.submit(h.context,h.submission(proposal=proposal),'clarification_key')
    value=h.wait(job.object_id)
    assert value.state=='waiting_clarification',value
    clarification=h.service.clarification(h.context,job.object_id)
    return value,clarification


def answer(value,index):
    question=value.questions[0]
    return ClarificationAnswer(clarification_id=value.object_id,
        answers=[Answer(question_id=question.question_id,option_id=question.options[index].option_id)])


def test_clarification_dynamic(tmp_path):
    with harness(tmp_path) as h:
        job,clarification=waiting(h)
        assert len(clarification.questions[0].options)==2 and not h.queries.executions
        h.service.answer(h.context,job.object_id,answer(clarification,0),'answer_key')
        final=h.wait(job.object_id,states=('completed','failed'))
        assert final.state=='completed',final
        assert h.queries.proposals[-1].time.start=='2026-09-29'
        assert final.object_id==job.object_id and final.budget.attempts_used==0


def test_clarification_duplicate(tmp_path):
    with harness(tmp_path) as h:
        job,clarification=waiting(h);body=answer(clarification,1)
        h.service.answer(h.context,job.object_id,body,'answer_key')
        final=h.wait(job.object_id,states=('completed','failed'));assert final.state=='completed',final
        assert h.service.answer(h.context,job.object_id,body,'answer_key')==final
        assert h.service.answer(h.context,job.object_id,body,'another_key')==final
        with pytest.raises(StateError,match='idempotency_conflict'):
            h.service.answer(h.context,job.object_id,answer(clarification,0),'answer_key')
        assert len(h.queries.executions)==1


def test_sse_reconnect(tmp_path):
    with harness(tmp_path) as h:
        barrier=Barrier();h.queries.barrier=barrier;h.start()
        job=h.service.submit(h.context,h.submission(),'sse_key');barrier.wait()
        initial=h.service.get(h.context,job.object_id).last_seq
        async def collect():
            stream=event_stream(h.service,h.context,job.object_id,initial-1,poll_seconds=.01)
            first=await anext(stream);barrier.release()
            remaining=[frame async for frame in stream]
            return [first,*remaining]
        frames=asyncio.run(collect());final=h.wait(job.object_id)
        observed=[int(frame.split(b'\n',1)[0][4:]) for frame in frames]
        assert observed==list(range(initial,final.last_seq+1)) and len(h.queries.executions)==1
        async def reconnect():return [f async for f in event_stream(h.service,h.context,job.object_id,final.last_seq)]
        assert asyncio.run(reconnect())==[]


def revoke(h):
    receipt=h.state.policy(denies=[{'actor_id':'owner1','metric_ids':['m_used'],'column_ids':[],
                                  'row_filters':[],'actions':['query','read']}])
    assert receipt.kind=='ok',receipt


def test_sse_revocation(tmp_path):
    with harness(tmp_path) as h:
        job=h.service.submit(h.context,h.submission(),'stream_key')
        async def inspect():
            stream=event_stream(h.service,h.context,job.object_id,poll_seconds=.01)
            first=await anext(stream);revoke(h)
            with pytest.raises(StopAsyncIteration):await anext(stream)
            await stream.aclose();return first
        assert asyncio.run(inspect()).startswith(b'id: 1')


def test_cancel_before_commit(tmp_path):
    with harness(tmp_path) as h:
        barrier=Barrier();h.queries.barrier=barrier;h.start()
        job=h.service.submit(h.context,h.submission(),'race_key');barrier.wait()
        final=h.service.cancel(h.context,job.object_id,'cancel_key');barrier.release()
        h.service.scheduler.queue.join()
        assert final.state=='cancelled' and h.service.get(h.context,job.object_id)==final
        assert final.outputs.result_ids==[]
        with h.state.db.transaction(write=False) as c:
            assert c.execute(select(func.count()).select_from(m.document_versions)).scalar()==0
            assert c.execute(select(func.count()).select_from(m.query_recipes)).scalar()==0
            records=[Artifacts(h.state.db,c).get('w_demo','execution_record',i,ExecutionRecord) for i in
                c.execute(select(m.artifacts.c.artifact_id).where(m.artifacts.c.kind=='execution_record')).scalars()]
            assert {r.state for r in records}=={'running','cancelled'} and all(r.result_id is None for r in records)


def test_commit_before_cancel(tmp_path):
    with harness(tmp_path) as h:
        job=submit(h);assert h.service.cancel(h.context,job.object_id,'late_cancel')==job
        assert h.service.get(h.context,job.object_id).outputs==job.outputs


def test_restart_no_model_resend(tmp_path):
    spy=GatewaySpy([])
    with harness(tmp_path,spy=spy,mode='live') as h:
        job=h.service.submit(h.context,h.submission(mode='live'),'restart_key')
        running=h.service.submit(h.context,h.submission(mode='live'),'running_key')
        h.service._progress('w_demo',running.object_id,'understanding')
        # Reopen the durable database with a fresh service and an empty recovery work queue.
        from openbi.application.service import RequestService
        from openbi.storage import Database
        from openbi.policy import Authorizer
        directory=h.state.db.data_dir;h.state.db.close()
        database=Database(directory,allowed_root=tmp_path)
        fresh=RequestService(database,Authorizer(database),h.settings,h.service.queries,h.proposals)
        fresh.start()
        try:
            observed=fresh.get(h.context,job.object_id)
            assert observed.state=='interrupted' and not spy.sent
            assert fresh.get(h.context,running.object_id).state=='interrupted'
            assert fresh.submit(h.context,h.submission(mode='live'),'restart_key')==observed
        finally:fresh.close();database.close()


def test_atomic_artifact_commit(tmp_path):
    with harness(tmp_path) as h:
        job=submit(h);check_graph(h,job)
        with h.state.db.transaction(write=False) as c:
            assert c.execute(select(func.count()).select_from(m.document_versions)).scalar()==1
            assert c.execute(select(func.count()).select_from(m.query_recipes)).scalar()==1
            events=Jobs(h.state.db,c).events('w_demo',job.object_id)
            assert events[-1].state=='completed' and events[-1].seq==job.last_seq
            records=[Artifacts(h.state.db,c).get('w_demo','execution_record',i,ExecutionRecord) for i in
                c.execute(select(m.artifacts.c.artifact_id).where(m.artifacts.c.kind=='execution_record')).scalars()]
            assert {r.state for r in records}=={'running','completed'}
        assert h.state.bindings.read_view(job.outputs.document_id,h.context).value.binding.entries[0].result_id==job.outputs.result_ids[0]


def test_commit_failure_orphans(tmp_path):
    with harness(tmp_path) as h:
        barrier=Barrier();h.queries.barrier=barrier;h.start()
        job=h.service.submit(h.context,h.submission(),'fault_key');barrier.wait()
        def fault(stage):
            if stage=='before_commit':
                if fault.armed:
                    fault.armed=False;raise OSError('synthetic disk failure')
        # Arm after all progress transactions: publishing is the first transaction with a staged version.
        original=h.state.db.store.prepare
        def prepare(data):
            result=original(data)
            if b'openbi/document_version/v1' in data:h.state.db.fault=fault;fault.armed=True
            return result
        fault.armed=False;h.state.db.store.prepare=prepare
        barrier.release();final=h.wait(job.object_id,states=('failed','completed'))
        assert final.state=='failed' and final.outputs.result_ids==[],final
        with h.state.db.transaction(write=False) as c:
            assert c.execute(select(func.count()).select_from(m.document_versions)).scalar()==0
            assert c.execute(select(func.count()).select_from(m.query_recipes)).scalar()==0
            published=list(c.execute(select(m.artifacts.c.kind)).scalars())
            assert 'result_envelope' not in published and 'fact_set' not in published
            refs=set(c.execute(select(m.artifacts.c.storage_ref)).scalars())
            assert h.state.db.store.orphans(refs)


def test_current_acl_before_publish(tmp_path):
    with harness(tmp_path) as h:
        barrier=Barrier();h.queries.barrier=barrier;h.start()
        job=h.service.submit(h.context,h.submission(),'acl_key');barrier.wait();revoke(h);barrier.release()
        final=h.wait(job.object_id,states=('completed','failed'))
        # storage rejects the now-obsolete pinned authorization before publishing under a new policy.
        assert final.state=='failed' and final.outcome=='invalid' and final.error.code=='stale_authorization',final
        assert final.outputs.result_ids==[] and len(h.queries.executions)==1
        with h.state.db.transaction(write=False) as c:
            assert c.execute(select(func.count()).select_from(m.document_versions)).scalar()==0
            assert not c.execute(select(m.artifacts.c.artifact_id).where(m.artifacts.c.kind=='result_envelope')).first()


def test_unsupported_terminal(tmp_path):
    with harness(tmp_path) as h:
        h.start();prop=evolve(h.state.proposal,object_id='unsupported_prop',operator='distinct_count')
        job=h.service.submit(h.context,h.submission(proposal=prop),'unsupported_key');final=h.wait(job.object_id)
        assert final.state=='completed' and final.outcome=='unsupported' and not h.queries.executions
        assert final.outputs.result_ids==[]


def test_denied_terminal(tmp_path):
    with harness(tmp_path) as h:
        h.queries.failure='access_denied';h.start()
        job=h.service.submit(h.context,h.submission(),'denied_key');final=h.wait(job.object_id)
        assert final.state=='completed' and final.outcome=='denied' and not h.queries.executions
        assert final.outputs.result_ids==[]


def test_live_loopback_mock(tmp_path,record_property):
    from application_http import loopback
    from openbi.config.settings import RuntimeSettings
    from openbi.models.gateway import ModelGateway
    from openbi.models.compatible_http import CompatibleHTTP
    with harness(tmp_path/'state',mode='live') as h:
        with loopback(tmp_path/'http',[completion('{'),completion(proposal_content(h.state.proposal))]) as server:
            config=h.settings.to_mapping();config['model']['providers'][0]['base_url']=server.base_url
            h.settings=RuntimeSettings.from_mapping(config);h.service.settings=h.settings
            h.gateway=ModelGateway(h.settings.model,lambda ref:'synthetic-key',adapter=CompatibleHTTP(verify=server.verify))
            h.proposals.gateway=h.gateway
            job=submit(h,mode='live');records=h.attempts(job.object_id)
            assert len(server.sent)==len(records)==job.budget.attempts_used==2
            assert [a.request_hash for a in records]==[bytes_hash(canonical_json(p)) for p in server.sent]
            assert [a.outcome for a in records]==['failed','succeeded']
            record_property('actual_sends',[{'ordinal':a.ordinal,'request_hash':a.request_hash,'outcome':a.outcome} for a in records])
    import httpx
    for label,replies,expected,count in [('invalid',[completion('{'),completion('{')],'invalid_model_output',2),
                                       ('timeout',[httpx.ReadTimeout('synthetic')],'model_timeout',1)]:
        spy=GatewaySpy(replies)
        with harness(tmp_path/label,spy=spy,mode='live') as h:
            h.start();job=h.service.submit(h.context,h.submission(mode='live'),label+'_key');final=h.wait(job.object_id)
            records=h.attempts(job.object_id)
            assert final.state=='failed' and final.error.code==expected and final.outputs.result_ids==[],final
            assert len(spy.sent)==len(records)==final.budget.attempts_used==count
            assert [a.request_hash for a in records]==[a.request_hash for a in spy.sent]
            assert not h.queries.executions
    with harness(tmp_path/'no-key',key=None,mode='live') as h:
        h.start();job=h.service.submit(h.context,h.submission(mode='live'),'no_key');final=h.wait(job.object_id)
        assert final.state=='failed' and final.error.code=='model_unavailable' and final.mode=='live'
        assert final.budget.attempts_used==0 and h.attempts(job.object_id)==[] and not h.queries.executions


def test_refresh_scoped_binding(tmp_path):
    with harness(tmp_path) as h:
        initial=submit(h);request=refresh_body(initial)
        job=h.service.refresh(h.context,initial.outputs.document_id,request,'refresh_key');final=h.wait(job.object_id)
        assert final.state=='completed',final
        assert final.outputs.version_id==initial.outputs.version_id
        assert final.outputs.run_binding_id!=initial.outputs.run_binding_id
        view=h.state.bindings.read_view(initial.outputs.document_id,h.context).value
        assert view.binding.actor_id=='owner1' and view.binding.revision==2
        assert view.binding.entries[0].pins.source_snapshot_id=='snap1'
        assert view.binding.entries[0].document_query_id!=view.binding.entries[0].query_id
        assert h.service.refresh(h.context,initial.outputs.document_id,request,'refresh_key')==final
        with pytest.raises(StateError,match='run_binding_conflict'):
            h.service.refresh(h.context,initial.outputs.document_id,request,'different_key')
