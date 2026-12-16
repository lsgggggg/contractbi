"""True TCP default application and model-only TLS fixtures for integrated evidence."""
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import HTTPServer, BaseHTTPRequestHandler
import json
from pathlib import Path
from queue import Queue, Empty
import ssl
import subprocess
from threading import Thread, Event
from time import monotonic, sleep
from uuid import uuid4

import httpx
import uvicorn
from application.default_app import (
    BASE, PRODUCT, LocalApp, authenticate, private_credentials, runtime_data, wait_for,
    record_safe, artifact, persisted, installation_snapshot,
)
from openbi.api.app import create_app
from openbi.application.query_services import RealQueryServices
from openbi.domain.contracts import JobSnapshot, ModelSettings, ProviderSetting
from openbi.policy.session import FileSecretStore
from openbi.presentation.bindings import present
from openbi.runtime.lifecycle import STARTUP_TIMEOUT_SECONDS, socket_identity


def proposal(question='Q01', missing_time=False):
    value=json.loads((PRODUCT/'tests/fixtures/onboarding/proposals'/ (question+'.json')).read_text())['proposal']
    if missing_time:value['time']=None
    return value


def completion(value):
    content=json.dumps({k:v for k,v in value.items() if k not in
        {'schema_version','object_id','workspace_id','provenance'}},ensure_ascii=False) if isinstance(value,dict) else value
    return {'choices':[{'message':{'role':'assistant','content':content},'finish_reason':'stop'}]}


@contextmanager
def endpoint(root, replies, *, delay=0):
    root=Path(root);root.mkdir(parents=True,exist_ok=False)
    conf=root/'certificate.conf';cert=root/'certificate.pem';key=root/'certificate.key'
    conf.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=127.0.0.1\n[ext]\nsubjectAltName=IP:127.0.0.1\n')
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-config',str(conf),'-keyout',str(key),'-out',str(cert)],check=True,capture_output=True,timeout=30)
    sent=[];ready=Event();stop=Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            assert self.path=='/v1/chat/completions'
            assert self.headers.get('Authorization')=='Bearer synthetic-key'
            size=int(self.headers['Content-Length']);assert 0<size<262144
            sent.append(json.loads(self.rfile.read(size)));ready.set()
            stop.wait(delay)
            reply=replies[len(sent)-1] if len(sent)<=len(replies) else None
            raw=json.dumps(reply).encode()
            try:
                self.send_response(200);self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
            except (BrokenPipeError,ConnectionResetError,ssl.SSLError):pass
    server=HTTPServer(('127.0.0.1',0),Handler)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
    server.socket=tls.wrap_socket(server.socket,server_side=True)
    value=type('MockEndpoint',(),{})()
    value.url='https://127.0.0.1:'+str(server.server_address[1])+'/v1'
    value.verify=ssl.create_default_context(cafile=str(cert));value.sent=sent;value.received=ready
    thread=Thread(target=server.serve_forever,name='application-integrated-model',daemon=False);thread.start()
    try:yield value
    finally:
        stop.set();server.shutdown();server.server_close();thread.join(5)
        assert not thread.is_alive()


def configure_live(runtime, mock, monkeypatch, *, attempts=2, timeout=10, credential=True):
    model=ModelSettings(max_attempts=attempts,max_output_tokens=2048,timeout_seconds=timeout,
        providers=[ProviderSetting(provider_id='local_model',base_url=mock.url,model='frozen-model',
                                   auth='bearer',secret_ref='application_mock')])
    mapping=runtime.settings.to_mapping();mapping.update(mode='live',model=model.model_dump(mode='json'))
    runtime.settings=type(runtime.settings).from_mapping(mapping)
    key = 'OPENBI_MODEL_KEY_' + model.providers[0].secret_ref.upper()
    if credential:
        monkeypatch.setenv(key, 'synthetic-key')
    else:
        monkeypatch.delenv(key, raising=False)


@contextmanager
def tcp_app(runtime, *, mock=None):
    # No dependencies argument. Only trust the test model's private CA; all HTTP,
    # model credential access, planner, compiler, executor and storage are real.
    app=create_app(settings=runtime.settings,instance_nonce=uuid4().hex)
    installation=app.state.installation
    assert type(installation.secrets) is FileSecretStore
    assert type(app.state.services.requests.queries) is RealQueryServices
    assert app.state.services.requests.presenter is present
    if mock is not None:app.state.services.requests.proposals.gateway.adapter.verify=mock.verify
    config=uvicorn.Config(app,host='127.0.0.1',port=runtime.settings.port,
        log_level='critical',access_log=False,timeout_graceful_shutdown=3)
    server=uvicorn.Server(config)
    thread=Thread(target=server.run,name='application-integrated-default-app',daemon=False);thread.start()
    try:
        wait_for(lambda: server.started or not thread.is_alive(),'default TCP lifespan',timeout=STARTUP_TIMEOUT_SECONDS)
        assert server.started and thread.is_alive()
        with httpx.Client(base_url=runtime.url,trust_env=False,timeout=15) as client:
            authenticate(client,private_credentials(runtime.path),runtime.url)
            assert client.get('/health/ready').status_code==200
            yield LocalApp(app,client,installation,runtime)
    finally:
        # IPC drain (70s), scheduler queue/join (10s each), Uvicorn grace (3s).
        server.should_exit=True;thread.join(100)
        assert not thread.is_alive()
        scheduler=app.state.services.requests.scheduler.thread
        assert scheduler is None or not scheduler.is_alive()
        assert socket_identity(runtime.path) is None
        runtime.observations['tcp_lifespan_and_scheduler_closed']=True
        runtime.check()


def request_body(mode='structured', *, output='both', question='Q01', missing_time=False):
    from openbi.storage.repositories import envelope
    body={**envelope('request_submission','client_integrated','w_demo'),
          'mode':mode,'output_mode':output,'locale':'zh-CN'}
    if mode=='structured':body['payload']={'proposal':proposal(question,missing_time)}
    elif mode=='offline_scenario':body['payload']={'scenario_id':'q01'}
    else:body['payload']={'provider_id':'local_model','text':'Sum permitted electricity for site A.'}
    return body


def post_request(client, body=None, key=None):
    result=client.post(BASE+'/requests',json=body or request_body(),
                       headers={'Idempotency-Key':key or uuid4().hex})
    assert result.status_code==202,result.text
    return JobSnapshot.model_validate(result.json())


def waiting(client, job):
    def get():
        response=client.get(BASE+'/jobs/'+job.object_id);assert response.status_code==200,response.text
        value=JobSnapshot.model_validate(response.json())
        if value.state in {'failed','completed','cancelled','interrupted'}:raise AssertionError(value)
        return value if value.state=='waiting_clarification' else None
    return wait_for(get,'real planner clarification',timeout=45)


def answer_body(client, job):
    result=client.get(BASE+'/jobs/'+job.object_id+'/clarifications/'+job.clarification_id)
    assert result.status_code==200,result.text
    value=result.json();question=value['questions'][0]
    option=next(o for o in question['options'] if o['label']=='today')
    return {'clarification_id':job.clarification_id,'answers':[
        {'question_id':question['question_id'],'option_id':option['option_id']}]},value


def answer(client, job, body, key):
    result=client.post(BASE+'/jobs/'+job.object_id+'/clarifications',json=body,
                       headers={'Idempotency-Key':key})
    assert result.status_code==202,result.text
    return JobSnapshot.model_validate(result.json())


def attempts(runtime, job_id):
    with persisted(runtime.path) as connection:
        ids=[r[0] for r in connection.execute('SELECT artifact_id FROM artifacts WHERE kind=?',('model_attempt',))]
    rows=[artifact(runtime.path,'model_attempt',i)[0] for i in ids]
    return [r for r in rows if r['job_id']==job_id]


def history(runtime, job_id):
    with persisted(runtime.path) as connection:
        return [json.loads(r[0]) for r in connection.execute(
            'SELECT snapshot FROM job_events WHERE job_id=? ORDER BY seq',(job_id,))]


def observe(record_property,runtime,job,**extra):
    record_safe(record_property,{**runtime.observations,'entry':'create_app(settings) without injected dependencies; real TCP',
        'job':job.model_dump(mode='json'),'model_attempts':attempts(runtime,job.object_id),
        'committed_events':history(runtime,job.object_id),**extra})


class EventStream:
    """Independent actual socket, bounded reader and no response fabrication."""
    def __init__(self,local,job,cursor=None):
        self.client=httpx.Client(base_url=local.runtime.url,trust_env=False,timeout=15)
        authenticate(self.client,private_credentials(local.runtime.path),local.runtime.url)
        headers={} if cursor is None else {'Last-Event-ID':str(cursor)}
        self.context=self.client.stream('GET',BASE+'/jobs/'+job.object_id+'/events',headers=headers)
        self.response=self.context.__enter__();assert self.response.status_code==200
        assert self.response.headers['cache-control']=='no-store'
        self.queue=Queue();self.events=[];self.failure=None;self.done=Event()
        def read():
            data=None
            try:
                for line in self.response.iter_lines():
                    if line.startswith('data: '):data=json.loads(line[6:])
                    if not line and data is not None:
                        self.events.append(data);self.queue.put(data);data=None
            except (httpx.ReadError,httpx.ReadTimeout) as error:self.failure=type(error).__name__
            finally:self.done.set()
        self.thread=Thread(target=read,name='application-integrated-sse',daemon=False);self.thread.start()
    def through(self,seq,timeout=20):
        deadline=monotonic()+timeout
        while not self.events or self.events[-1]['seq']<seq:
            remaining=deadline-monotonic();assert remaining>0,'missing committed SSE event'
            try:self.queue.get(timeout=remaining)
            except Empty:raise AssertionError('SSE event timeout') from None
        return list(self.events)
    def close(self):
        self.response.close();self.context.__exit__(None,None,None);self.client.close()
        self.thread.join(16);assert not self.thread.is_alive()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
