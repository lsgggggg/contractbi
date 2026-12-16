"""Default production composition, actual sockets, native state and real execution results."""
import json
import socket
from threading import Event
from uuid import uuid4

from application.default_app import (BASE, ORACLE, artifact, current_policy, drain, empty_terminal,
    execution_records, get_view, normal_server, observe_execution, output_counts,
    output_hashes, record_safe, runtime_data, wait_for, wait_job)
from application.integrated import (EventStream, answer, answer_body, attempts, completion,
    configure_live, endpoint, history, observe, post_request, proposal, request_body,
    tcp_app, waiting)
from openbi.domain.contracts import JobSnapshot, PolicyPublishInput, PolicyRelease
from openbi.domain.hashing import content_hash, canonical_json, bytes_hash
from openbi.application.service import successful
from openbi.storage import Jobs


def offline(tmp_path,record_property,mode):
    with runtime_data('integrated-offline-'+mode,tmp_path) as runtime:
        with tcp_app(runtime) as local:
            job=wait_job(local.client,post_request(local.client,request_body('offline_scenario',output=mode)).object_id)
            assert job.state=='completed' and job.outcome=='answered' and job.mode=='offline_scenario'
            assert job.output_mode==mode and job.budget.attempts_used==0 and not attempts(runtime,job.object_id)
            result,_=artifact(runtime.path,'result_envelope',job.outputs.result_ids[0])
            assert result['rows']==ORACLE['expected_rows']
            if mode=='dashboard':get_view(local.client,job)
            else:assert job.outputs.document_id is None and job.outputs.version_id is None
            observed={'actual_rows':result['rows'],'independent_expected_rows':ORACLE['expected_rows']}
            observe(record_property,runtime,job,**observed)


def test_default_offline_number(tmp_path,record_property):offline(tmp_path,record_property,'number')
def test_default_offline_dashboard(tmp_path,record_property):offline(tmp_path,record_property,'dashboard')


def live(tmp_path,monkeypatch,record_property,branch):
    settings={
        'unavailable':([],2,10,0,False,'model_unavailable',0),
        'success':([completion(proposal())],2,10,0,True,None,1),
        'invalid_json':([completion('{')],1,10,0,True,'invalid_model_output',1),
        'timeout':([completion(proposal())],2,1,2,True,'model_timeout',1),
        'repair_once':([completion('{'),completion(proposal())],2,10,0,True,None,2),
        'repair_exhausted':([completion('{'),completion('{')],2,10,0,True,'invalid_model_output',2),
    }
    replies,limit,timeout,delay,credential,error,used=settings[branch]
    with endpoint(tmp_path/'model',replies,delay=delay) as mock:
        with runtime_data('integrated-live-'+branch,tmp_path) as runtime:
            configure_live(runtime,mock,monkeypatch,attempts=limit,timeout=timeout,credential=credential)
            with tcp_app(runtime,mock=mock) as local:
                job=wait_job(local.client,post_request(local.client,request_body('live')).object_id)
                drain(local.service)
                assert job.mode=='live' and job.budget.attempts_used==used
                assert len(mock.sent)==used
                rows=attempts(runtime,job.object_id)
                complete=[r for r in rows if r['outcome']!='reserved']
                assert len(complete)==used and len({r['attempt_id'] for r in complete})==used
                assert [r['request_hash'] for r in sorted(complete,key=lambda r:r['ordinal'])]==[bytes_hash(canonical_json(p)) for p in mock.sent]
                assert all(r['provider_id']=='local_model' for r in complete)
                assert all(p['model']=='frozen-model' and not p.get('stream',False) for p in mock.sent)
                # Check the actual transmitted catalog against the logical
                # metadata whitelist, plus credential and physical-file guards.
                wire=json.dumps(mock.sent,ensure_ascii=False)
                assert 'synthetic-key' not in wire and 'station_day.csv' not in wire
                for payload in mock.sent:
                    catalog=json.loads(payload['messages'][0]['content'].split('Authorized catalog: ',1)[1])
                    assert set(catalog)=={'catalog_release_id','metrics','dimensions'}
                    assert all(set(metric)=={'metric_id','label'} for metric in catalog['metrics'])
                    assert all(set(dimension)=={'dimension_id','label'} for dimension in catalog['dimensions'])
                if error:
                    assert job.state=='failed' and job.error.code==error and job.outcome==('timeout' if error=='model_timeout' else 'invalid')
                    empty_terminal(local.installation.db,job)
                    assert not execution_records(local.installation.db,job.object_id)
                else:
                    assert job.state=='completed' and job.outcome=='answered'
                    view=get_view(local.client,job)
                    assert view.results[0].rows==ORACLE['expected_rows']
                    assert {r.state for r in execution_records(local.installation.db,job.object_id)}=={'running','completed'}
                observe(record_property,runtime,job,actual_model_sends=len(mock.sent),
                    actual_model_request_bodies=mock.sent,logical_attempts=complete,
                    tls_boundary='Actual loopback HTTPS; only private test CA trusted on existing production adapter; certificate verification enabled.')


def test_default_live_unavailable(tmp_path,monkeypatch,record_property):live(tmp_path,monkeypatch,record_property,'unavailable')
def test_default_live_mock_success(tmp_path,monkeypatch,record_property):live(tmp_path,monkeypatch,record_property,'success')
def test_default_live_mock_invalid_json(tmp_path,monkeypatch,record_property):live(tmp_path,monkeypatch,record_property,'invalid_json')
def test_default_live_mock_timeout(tmp_path,monkeypatch,record_property):live(tmp_path,monkeypatch,record_property,'timeout')
def test_default_live_mock_repair_once(tmp_path,monkeypatch,record_property):live(tmp_path,monkeypatch,record_property,'repair_once')
def test_default_live_mock_repair_exhausted(tmp_path,monkeypatch,record_property):live(tmp_path,monkeypatch,record_property,'repair_exhausted')


def clarification(local):
    job=waiting(local.client,post_request(local.client,request_body(output='number',question='Q06',missing_time=True)))
    body,issued=answer_body(local.client,job)
    return job,body,issued


def test_default_dynamic_clarification_duplicate(tmp_path,record_property):
    with runtime_data('integrated-clarification',tmp_path) as runtime:
        with tcp_app(runtime) as local:
            job,body,issued=clarification(local)
            assert not execution_records(local.installation.db,job.object_id)
            accepted=answer(local.client,job,body,'answer-original')
            final=wait_job(local.client,accepted.object_id)
            assert final.state=='completed' and final.outcome=='answered'
            assert answer(local.client,job,body,'answer-original')==final
            assert answer(local.client,job,body,'answer-duplicate')==final
            result,_=artifact(runtime.path,'result_envelope',final.outputs.result_ids[0])
            assert result['rows']==[[0]]
            records=execution_records(local.installation.db,final.object_id)
            assert len([r for r in records if r.state=='completed'])==1
            reread=local.client.get(BASE+'/jobs/'+job.object_id+'/clarifications/'+job.clarification_id)
            assert reread.status_code==200 and reread.json()=={**issued,'answered':body['answers']}
            observe(record_property,runtime,final,issued_questions=issued,actual_answer=body,
                actual_rows=result['rows'],duplicate_answers=2,completed_executions=1)


def test_default_sse_continuous_reconnect(tmp_path,record_property):
    with runtime_data('integrated-sse',tmp_path) as runtime:
        with tcp_app(runtime) as local:
            job,body,issued=clarification(local)
            with EventStream(local,job) as stream:
                stream.through(job.last_seq)
                assert not stream.done.is_set()
                final=wait_job(local.client,answer(local.client,job,body,'continuous-answer').object_id)
                delivered=stream.through(final.last_seq)
                assert stream.done.wait(5) and stream.failure is None
                assert delivered==history(runtime,job.object_id)
            # New real job: disconnect while it is waiting, then supplement only committed history.
            second,body2,_=clarification(local)
            with EventStream(local,second) as first:
                first.through(second.last_seq);cursor=first.events[-1]['seq']
            final2=wait_job(local.client,answer(local.client,second,body2,'reconnect-answer').object_id)
            with EventStream(local,second,cursor) as resumed:
                supplemented=resumed.through(final2.last_seq)
                assert resumed.done.wait(5) and resumed.failure is None
            committed=history(runtime,second.object_id)
            assert supplemented==[e for e in committed if e['seq']>cursor]
            assert len([r for r in execution_records(local.installation.db,second.object_id) if r.state=='completed'])==1
            response=local.client.get(BASE+'/jobs/'+second.object_id+'/events',headers={'Last-Event-ID':str(final2.last_seq)})
            assert response.status_code==200 and response.content==b''
            observe(record_property,runtime,final2,continuous_job=final.object_id,
                continuous_delivered=delivered,reconnect_cursor=cursor,reconnect_delivered=supplemented,
                completed_executions_per_job=1,source='Two independent real TCP connections; no ASGI buffering or fake events.')


def test_default_sse_revoked_stream(tmp_path,record_property):
    with runtime_data('integrated-sse-revoke',tmp_path) as runtime:
        with tcp_app(runtime) as local:
            job,_,_=clarification(local)
            with EventStream(local,job) as stream:
                stream.through(job.last_seq)
                before=list(stream.events)
                policy=current_policy(runtime.path);version=policy['version']
                policy.update(object_id='policy_integrated_revoke',version=version+1)
                for principal in policy['grants']:
                    principal['actions']=[a for a in principal['actions'] if a!='read']
                policy['content_hash']=content_hash('policy_release',policy)
                receipt=successful(local.installation.policies.publish_policy(PolicyPublishInput(
                    base_policy_version=version,policy=PolicyRelease.model_validate(policy)),local.context('admin')))
                assert stream.done.wait(5) and stream.failure is None
                assert stream.events==before
            response=local.client.get(BASE+'/jobs/'+job.object_id+'/events')
            assert response.status_code in {403,404}
            assert not execution_records(local.installation.db,job.object_id)
            observe(record_property,runtime,job,delivered_before_revocation=before,
                events_after_revocation=0,reconnect_status=response.status_code,
                actual_policy_receipt=receipt.model_dump(mode='json'))


def test_default_idempotency_http_conflict(tmp_path,record_property):
    with runtime_data('integrated-idempotency',tmp_path) as runtime:
        with tcp_app(runtime) as local:
            body=request_body();first=post_request(local.client,body,'same-key')
            assert post_request(local.client,body,'same-key').object_id==first.object_id
            final=wait_job(local.client,first.object_id)
            assert post_request(local.client,body,'same-key')==final
            body['output_mode']='number'
            conflict=local.client.post(BASE+'/requests',json=body,headers={'Idempotency-Key':'same-key'})
            assert conflict.status_code==409 and conflict.json()['error']['code']=='idempotency_conflict'
            assert len([r for r in execution_records(local.installation.db,first.object_id) if r.state=='completed'])==1
            observe(record_property,runtime,final,conflict_status=409,completed_executions=1)


def test_default_cancel_before_commit(tmp_path,monkeypatch,record_property):
    reached=Event();release=Event()
    with runtime_data('integrated-cancel-commit',tmp_path) as runtime:
        with tcp_app(runtime) as local:
            baseline=output_counts(local.installation.db)
            def hold(executor,value):
                assert value.kind=='ok' and value.value.result.rows==ORACLE['expected_rows']
                reached.set();assert release.wait(30)
            with observe_execution(monkeypatch,local.installation.db,hold) as observed:
                try:
                    accepted=post_request(local.client)
                    assert reached.wait(40)
                    reply=local.client.post(BASE+'/jobs/'+accepted.object_id+'/cancel',json={},
                        headers={'Idempotency-Key':'cancel-before-commit'})
                    assert reply.status_code==202,reply.text
                    cancelled=JobSnapshot.model_validate(reply.json());assert cancelled.state=='cancelled'
                finally:release.set()
                drain(local.service)
            final=wait_job(local.client,accepted.object_id)
            assert final==cancelled and output_counts(local.installation.db)==baseline
            empty_terminal(local.installation.db,final)
            assert observed[0]['answer'].value.record.state=='completed'
            observe(record_property,runtime,final,real_rows_before_cancellation=ORACLE['expected_rows'],
                output_counts_before=baseline,output_counts_after=output_counts(local.installation.db),
                race_boundary='Actual QueryExecutor completion held before atomic publication; HTTP cancel wins.')


def test_default_commit_before_cancel(tmp_path,record_property):
    with runtime_data('integrated-late-cancel',tmp_path) as runtime:
        with tcp_app(runtime) as local:
            final=wait_job(local.client,post_request(local.client).object_id);assert final.state=='completed'
            before=output_hashes(local.installation.db)
            reply=local.client.post(BASE+'/jobs/'+final.object_id+'/cancel',json={},headers={'Idempotency-Key':'late-cancel'})
            assert reply.status_code==202 and JobSnapshot.model_validate(reply.json())==final
            assert output_hashes(local.installation.db)==before
            get_view(local.client,final)
            observe(record_property,runtime,final,late_cancel_status=202,immutable_outputs_preserved=True)


def test_default_restart_no_model_resend(tmp_path,monkeypatch,record_property):
    with endpoint(tmp_path/'model',[completion(proposal('Q06',True))]) as mock:
        with runtime_data('integrated-restart-live',tmp_path) as runtime:
            configure_live(runtime,mock,monkeypatch)
            with tcp_app(runtime,mock=mock) as local:
                job=waiting(local.client,post_request(local.client,request_body('live',output='number')))
                assert len(mock.sent)==1 and job.budget.attempts_used==1
                assert len([r for r in attempts(runtime,job.object_id) if r['outcome']!='reserved'])==1
                assert not execution_records(local.installation.db,job.object_id)
            # A fresh OS process uses runtime's normal production runtime.server and
            # no model trust injection. Recovery must not contact the TLS mock.
            with normal_server(runtime) as (receipt,client):
                response=client.get(BASE+'/jobs/'+job.object_id);assert response.status_code==200
                final=JobSnapshot.model_validate(response.json())
                assert final.state=='waiting_clarification' and final.mode=='live'
                assert final.clarification_id==job.clarification_id and final.last_seq==job.last_seq
                reread=client.get(BASE+'/jobs/'+job.object_id+'/clarifications/'+job.clarification_id)
                assert reread.status_code==200 and reread.json()['answered']==[]
                assert final.budget.attempts_used==1 and len(mock.sent)==1
                assert not final.outputs.result_ids
                observe(record_property,runtime,final,actual_model_sends_before=1,actual_model_sends_after=1,
                    restart_entry='Fresh normal runtime default_argv -> openbi.runtime.server OS process',
                    fresh_server_pid=receipt.pid,unfinished_state_before_stop='waiting_clarification')


def test_default_edit_version_conflict(tmp_path,record_property):
    with runtime_data('integrated-version-conflict',tmp_path) as runtime:
        with tcp_app(runtime) as local:
            original=wait_job(local.client,post_request(local.client).object_id);view=get_view(local.client,original)
            from openbi.storage.repositories import envelope
            body={**envelope('edit_proposal','edit_integrated','w_demo'),
                'dashboard_id':original.outputs.document_id,'base_version_id':original.outputs.version_id,
                'target_widget_id':view.version.document_snapshot.widgets[0].widget_id,
                'action':{'kind':'restyle','title':'Integrated revised title'}}
            path=BASE+'/dashboards/'+original.outputs.document_id+'/edits'
            first=local.client.post(path,json=body,headers={'Idempotency-Key':'edit-first'})
            assert first.status_code==202,first.text
            revised=wait_job(local.client,first.json()['object_id']);assert revised.state=='completed'
            drain(local.service)
            assert revised.outputs.version_id != body['base_version_id']
            assert get_view(local.client,revised).version.object_id==revised.outputs.version_id
            before=output_hashes(local.installation.db)
            from sqlalchemy import select, func
            from openbi.storage import Artifacts, StateError, models as m
            from openbi.domain.contracts import EditProposal, StructuredSubmission
            import pytest
            def state_counts():
                with local.installation.db.transaction(write=False) as connection:
                    counts={name:connection.execute(select(func.count()).select_from(getattr(m,name))).scalar_one()
                        for name in ['jobs','idempotency_keys','job_events']}
                    # HTTP authorization may legitimately append audit records;
                    # rejected/replayed edits must add no request or outputs.
                    counts['request_artifacts']=connection.execute(select(func.count()).select_from(m.artifacts)
                        .where(m.artifacts.c.kind=='request_submission')).scalar_one()
                    return counts
            counts_before=state_counts()
            with local.installation.db.transaction(write=False) as connection:
                submission=Artifacts(local.installation.db,connection).get('w_demo','request_submission',
                    revised.request_id,StructuredSubmission)
            replay=local.client.post(path,json=body,headers={'Idempotency-Key':'edit-first'})
            assert replay.status_code==202,replay.text
            assert JobSnapshot.model_validate(replay.json())==revised
            assert state_counts()==counts_before and output_hashes(local.installation.db)==before
            stale=local.client.post(path,json=body,headers={'Idempotency-Key':'edit-stale'})
            assert stale.status_code==409,stale.text
            assert stale.json()['error']['code']=='version_conflict'
            assert state_counts()==counts_before and output_hashes(local.installation.db)==before
            changed={**body,'action':{'kind':'restyle','title':'Different request body'}}
            conflict=local.client.post(path,json=changed,headers={'Idempotency-Key':'edit-first'})
            assert conflict.status_code==409,conflict.text
            assert conflict.json()['error']['code']=='idempotency_conflict'
            assert state_counts()==counts_before and output_hashes(local.installation.db)==before
            # Exercise the write boundary itself: another caller can persist a
            # receipt after edit's preflight lookup and before its claim.
            context=local.context('edit')
            def claim(key, edit_body):
                return local.service._claim(context,submission,key,operation='edit',
                    target=original.outputs.document_id,version=body['base_version_id'],
                    original=EditProposal.model_validate(edit_body))
            claimed,reused=claim('edit-first',body)
            assert reused and claimed==revised
            assert state_counts()==counts_before and output_hashes(local.installation.db)==before
            for key,edit_body,code in [('edit-stale-transaction',body,'version_conflict'),
                                     ('edit-first',changed,'idempotency_conflict')]:
                with pytest.raises(StateError) as caught:claim(key,edit_body)
                assert caught.value.code==code
                assert state_counts()==counts_before and output_hashes(local.installation.db)==before
            assert get_view(local.client,revised).version.object_id==revised.outputs.version_id
            observe(record_property,runtime,revised,stale_accept_status=409,stale_error=stale.json(),jobs_unchanged=True,original_version=view.version.object_id,
                revised_version=revised.outputs.version_id,immutable_head_after_conflict=True,
                replay_after_head_advance=replay.json(),changed_body_error=conflict.json(),
                state_counts_before=counts_before,state_counts_after=state_counts(),
                write_boundary_replay_verified=True,write_boundary_stale_rolled_back=True,
                write_boundary_body_conflict_verified=True)


def test_live_https_cancel_in_flight(tmp_path, monkeypatch, record_property):
    with endpoint(tmp_path / 'model', [completion(proposal())], delay=10) as mock:
        with runtime_data('https-cancel', tmp_path) as runtime:
            configure_live(runtime, mock, monkeypatch, timeout=20)
            with tcp_app(runtime, mock=mock) as local:
                assert local.client.get('/health/ready').json()['mode'] == 'live'
                submitted = post_request(local.client, request_body('live'))
                assert mock.received.wait(10)
                reply = local.client.post(f'{BASE}/jobs/{submitted.object_id}/cancel', json={},
                                          headers={'Idempotency-Key': uuid4().hex})
                assert reply.status_code == 202
                final = wait_job(local.client, submitted.object_id)
                drain(local.service)
                assert final.state == 'cancelled' and final.outcome == 'cancelled'
                empty_terminal(local.installation.db, final)
                assert not execution_records(local.installation.db, final.object_id)
                assert len(mock.sent) == 1
                assert any(row['outcome'] == 'cancelled' for row in attempts(runtime, submitted.object_id))
                observe(record_property, runtime, final, actual_model_sends=1)


def test_live_https_clarification_resumes_without_resending(tmp_path, monkeypatch, record_property):
    with endpoint(tmp_path / 'model', [completion(proposal('Q06', missing_time=True))]) as mock:
        with runtime_data('https-clarify', tmp_path) as runtime:
            configure_live(runtime, mock, monkeypatch)
            with tcp_app(runtime, mock=mock) as local:
                body = request_body('live', output='number')
                body['payload']['text'] = 'How many readings were submitted?'
                first = waiting(local.client, post_request(local.client, body))
                assert not execution_records(local.installation.db, first.object_id)
                selected, issued = answer_body(local.client, first)
                final = wait_job(local.client, answer(local.client, first, selected, uuid4().hex).object_id)
                assert final.state == 'completed' and final.outcome == 'answered'
                result, _ = artifact(runtime.path, 'result_envelope', final.outputs.result_ids[0])
                assert result['rows'] == [[0]]
                assert first.object_id == final.object_id and len(mock.sent) == final.budget.attempts_used == 1
                assert mock.sent[0]['messages'][1] == {'role': 'user', 'content': body['payload']['text']}
                observe(record_property, runtime, final, actual_model_sends=1, clarification=issued)


def test_offline_configured_provider_never_receives_requests(tmp_path, monkeypatch, record_property):
    external = []
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex

    def check(address):
        if isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1'):
            external.append(address[0])
            raise AssertionError('Unexpected non-loopback connection')

    def guarded_connect(connection, address):
        check(address)
        return connect(connection, address)

    def guarded_connect_ex(connection, address):
        check(address)
        return connect_ex(connection, address)

    monkeypatch.setattr(socket.socket, 'connect', guarded_connect)
    monkeypatch.setattr(socket.socket, 'connect_ex', guarded_connect_ex)
    with endpoint(tmp_path / 'model', [completion(proposal())]) as mock:
        with runtime_data('https-offline', tmp_path) as runtime:
            configure_live(runtime, mock, monkeypatch)
            runtime.settings = runtime.settings.model_copy(update={'mode': 'offline'})
            with tcp_app(runtime, mock=mock) as local:
                assert local.client.get('/health/ready').json()['mode'] == 'offline'
                refused = wait_job(local.client, post_request(local.client, request_body('live')).object_id)
                assert refused.error.code == 'model_unavailable' and refused.budget.attempts_used == 0
                preset = post_request(local.client, request_body('offline_scenario', output='number'))
                final = wait_job(local.client, preset.object_id)
                result, _ = artifact(runtime.path, 'result_envelope', final.outputs.result_ids[0])
                assert result['rows'] == ORACLE['expected_rows']
                assert not mock.sent and not attempts(runtime, refused.object_id) and not attempts(runtime, final.object_id)
                assert external == []
                observe(record_property, runtime, final, actual_model_sends=0, non_loopback_connects=0)
