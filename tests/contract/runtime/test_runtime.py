"""Configuration, readiness, lifecycle and management protocol regressions."""
import copy
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openbi.config.settings import RuntimeSettings, load_settings, SettingsError, default_mapping
from openbi.domain import contracts as dto
from openbi.runtime import lifecycle, admin_cli
from openbi.runtime.errors import RuntimeFailure
from openbi.runtime.preflight import RootIdentity, preflight, check_paths
from openbi.runtime.processes import identity
from openbi.api.health.routes import HealthState, create_router
from tests.support.runtime.server import server, worker_argv, synthetic_permission, browser_server, browser_session
from tests.support.runtime import ipc_native

ROOT = Path(__file__).resolve().parents[3]


def rejects(f,typ=SettingsError,code=None):
    try: f()
    except typ as error:
        if code: assert error.code==code,(error.code,code)
        return error
    raise AssertionError('rejection not observed')


def scenario(tmp_path, name):
    d=tmp_path/name;d.mkdir(exist_ok=True)
    inputs=d/'inputs';inputs.mkdir(exist_ok=True)
    with socket.socket() as s: s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    value=default_mapping(str(d/'state'),[str(inputs)]);value['port']=port
    return RuntimeSettings.from_mapping(value)


def config(s,name='settings.json'):
    p=Path(s.data_dir).parent/name;p.write_text(json.dumps(s.to_mapping()));return p


def invoke(args):
    return subprocess.run([sys.executable, "-m", "openbi.runtime.cli", *args],
                          cwd=ROOT, text=True, capture_output=True, timeout=30)


def schema(name): return json.loads((ROOT/'contracts/auxiliary'/(name+'.schema.json')).read_text())


def node_validate(tmp_path,name,values):
    script='const fs=require("fs"),Ajv=require("ajv/dist/2020");const v=new Ajv({strict:false}).compile(JSON.parse(fs.readFileSync(process.argv[1])));console.log(JSON.stringify(JSON.parse(fs.readFileSync(process.argv[2])).map(x=>v(x))));'
    file=tmp_path/('validator_'+secrets.token_hex(4)+'.json');file.write_text(json.dumps(values))
    r=subprocess.run(["node",'-e',script,str(ROOT/'contracts/auxiliary'/(name+'.schema.json')),str(file)],
              cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert r.returncode==0,r.stderr
    return json.loads(r.stdout)


def test_settings_priority(tmp_path):
    s=scenario(tmp_path, 'priority');p=config(s);envfile=tmp_path/'explicit-product.env'
    value=s.to_mapping();value['query']['threads']=3;p.write_text(json.dumps(value))
    envfile.write_text('OPENBI_SETTINGS__QUERY__THREADS=4\n')
    assert load_settings(data_dir=s.data_dir,environ={}).query.threads==2
    assert load_settings(config=p,environ={}).query.threads==3
    assert load_settings(config=p,env_file=envfile,environ={}).query.threads==4
    assert load_settings(config=p,env_file=envfile,environ={'OPENBI_SETTINGS__QUERY__THREADS':'5'}).query.threads==5
    assert load_settings(config=p,env_file=envfile,environ={'OPENBI_SETTINGS__QUERY__THREADS':'5'},cli={'query':{'threads':6}}).query.threads==6


def test_settings_each_leaf(tmp_path):
    s=scenario(tmp_path, 'leaves');base=s.to_mapping();count=0
    for group in ('query','import_limits','model'):
        for key,value in base[group].items():
            if key=='providers': continue
            changed=999 if key=='max_rows' else value+1
            result=load_settings(data_dir=s.data_dir,allowed_resource_roots=s.allowed_resource_roots,
                environ={'OPENBI_SETTINGS__'+group.upper()+'__'+key.upper():str(changed)})
            assert getattr(getattr(result,group),key)==changed;count+=1
    assert count==14
    for key,value in [('port',19090),('host','localhost'),('mode','live'),('data_dir',str(tmp_path/'another')),
                      ('allowed_resource_roots',[str(tmp_path)])]:
        result=load_settings(data_dir=s.data_dir,environ={'OPENBI_SETTINGS__'+key.upper():json.dumps(value)})
        assert getattr(result,key)==value


def test_settings_unknown_layers(tmp_path):
    s=scenario(tmp_path, 'unknown');p=config(s);bad=s.to_mapping();bad['unknown']='sentinel';p.write_text(json.dumps(bad))
    rejects(lambda:load_settings(config=p,environ={}))
    env=tmp_path/'unknown-product.env';env.write_text('OPENBI_SETTINGS__QUERY__TYPO=1\n')
    rejects(lambda:load_settings(data_dir=s.data_dir,env_file=env,environ={}))
    rejects(lambda:load_settings(data_dir=s.data_dir,environ={'OPENBI_SETTINGS__X':'1'}))
    rejects(lambda:load_settings(data_dir=s.data_dir,environ={},cli={'query':{'typo':1}}))


def test_settings_strict_values(tmp_path):
    s=scenario(tmp_path, 'strict');p=config(s)
    for v in ('true','"2"','0','-1','NaN'):
        rejects(lambda:load_settings(config=p,environ={'OPENBI_SETTINGS__QUERY__THREADS':v}))
    for field,value in [('port',True),('data_dir','relative'),('port',65536)]:
        bad=s.to_mapping();bad[field]=value;rejects(lambda:RuntimeSettings.from_mapping(bad))
    p.write_text('{"mode":"offline","mode":"live"}');rejects(lambda:load_settings(config=p,environ={}))


def test_settings_complete_config(tmp_path):
    s=scenario(tmp_path, 'complete');p=config(s);value=s.to_mapping();value.pop('model');p.write_text(json.dumps(value))
    rejects(lambda:load_settings(config=p,environ={}))
    rejects(lambda:load_settings(data_dir=s.data_dir,environ={},require_config=True),code='invalid_contract')


def test_settings_no_implicit_env(tmp_path):
    s=scenario(tmp_path, 'implicit')
    with patch('openbi.config.settings.Path.read_text',side_effect=AssertionError('implicit read')):
        assert load_settings(data_dir=s.data_dir,environ={}).mode=='offline'


def test_settings_conflict(tmp_path):
    s=scenario(tmp_path, 'conflict');p=config(s)
    for overlay in ({'mode':'live'},{'data_dir':str(tmp_path)}):
        rejects(lambda:load_settings(config=p,cli=overlay,environ={}),code='config_conflict')
    rejects(lambda:load_settings(config=p,environ={'OPENBI_SETTINGS__MODE':'live'}),code='config_conflict')
    r=invoke(['up','--config',str(p),'--mode','live','--data-dir',s.data_dir,'--json'])
    assert r.returncode==3 and json.loads(r.stdout)['error']['code']=='config_conflict'


def test_settings_id_boundaries(tmp_path):
    from jsonschema import Draft202012Validator
    values=[];expected=[]
    for key in ('provider_id','secret_ref'):
        for ident,ok in [('p',True),('p'+'a'*63,True),('p'+'a'*64,False),('Provider',False),('a\n',False)]:
            p=dict(provider_id='p',base_url='https://example.invalid',model='x',auth='bearer',secret_ref='s');p[key]=ident
            values.append(p);expected.append(ok)
            assert Draft202012Validator(schema('ProviderSetting')).is_valid(p)==ok
            try:dto.ProviderSetting.model_validate(p);actual=True
            except ValueError:actual=False
            assert actual==ok
    assert node_validate(tmp_path, 'ProviderSetting',values)==expected


def test_settings_schema_parity(tmp_path):
    s=scenario(tmp_path, 'parity')
    assert RuntimeSettings.model_json_schema()==dto.RuntimeSettings.model_json_schema()
    from jsonschema import Draft202012Validator
    Draft202012Validator(schema('RuntimeSettings')).validate(s.to_mapping())
    assert dto.RuntimeSettings.model_validate(s.to_mapping()).model_dump()==s.to_mapping()
    assert node_validate(tmp_path, 'RuntimeSettings',[s.to_mapping()])==[True]


def test_settings_public_projection(tmp_path):
    s=scenario(tmp_path, 'public');v=s.to_mapping();v['model']['providers']=[dict(provider_id='p',base_url='https://example.invalid',model='secret_model',auth='bearer',secret_ref='secret_ref1')]
    s=RuntimeSettings.from_mapping(v);value=s.public_view(lambda ref:True,{'p':['json_proposal']})
    assert value['providers']==[dict(provider_id='p',configured=True,auth_present=True,capabilities=['json_proposal'])]
    dto.PublicSettings.model_validate(value)
    assert all(x not in json.dumps(value) for x in ('secret_ref1','secret_model','example.invalid',s.data_dir,'base_url'))
    bad=copy.deepcopy(value);bad['providers'][0]['secret_ref']='bad'
    assert node_validate(tmp_path, 'PublicSettings',[value,bad])==[True,False]


def test_settings_resource_roots(tmp_path):
    s=scenario(tmp_path, 'resource');p=Path(s.allowed_resource_roots[0]);(p/'inside.csv').write_text('x\n1\n')
    assert s.authorize_resource(str(p/'inside.csv'))==str(p/'inside.csv')
    rejects(lambda:s.authorize_resource(str(p.parent/'sibling.csv')))
    link=p/'escape';link.symlink_to(tmp_path);rejects(lambda:s.authorize_resource(str(link/'outside')))


def test_settings_three_paths(tmp_path):
    s=scenario(tmp_path, 'three');v=s.to_mapping()
    for name,data,roots in [('dev',s.data_dir,s.allowed_resource_roots),('wheel',str(tmp_path/'wheel'),s.allowed_resource_roots),('container','/data',['/inputs'])]:
        value=dict(v,data_dir=data,allowed_resource_roots=roots);p=tmp_path/('runtime-settings.'+name+'.json');p.write_text(json.dumps(value))
        assert load_settings(config=p,environ={},cli={'mode':'offline','data_dir':data}).data_dir==data
        rejects(lambda:load_settings(config=p,environ={},cli={'data_dir':str(tmp_path/'wrong')}),code='config_conflict')


def test_preflight_permission(tmp_path):
    s=scenario(tmp_path, 'permission')
    rejects(lambda:preflight(s,lambda p:{'effective_isolation':False}),RuntimeFailure,'unsafe_data_dir')
    assert not Path(s.data_dir).exists()


def test_preflight_mount_change(tmp_path):
    s=scenario(tmp_path, 'mount');guard,_=check_paths(s,synthetic_permission);r=guard.roots[0]
    guard.roots=(RootIdentity(r.path,r.device+1,r.inode),)+guard.roots[1:]
    rejects(guard.verify,RuntimeFailure,'unsafe_data_dir')


def test_preflight_missing_root(tmp_path):
    s=scenario(tmp_path, 'missing-root');v=s.to_mapping();v['allowed_resource_roots']=[str(tmp_path/'nonexistent')]
    rejects(lambda:preflight(RuntimeSettings.from_mapping(v),synthetic_permission),RuntimeFailure,'unsafe_data_dir')


def test_preflight_loopback(tmp_path):
    s=scenario(tmp_path, 'host');v=s.to_mapping();v['host']='0.0.0.0'
    rejects(lambda:preflight(RuntimeSettings.from_mapping(v),synthetic_permission),RuntimeFailure,'invalid_contract')


def test_health_offline():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app=FastAPI();state=HealthState('offline',True,True);app.include_router(create_router(state))
    with TestClient(app) as client:
        for route in ('/health/live','/health/ready','/capabilities'):
            r=client.get(route);assert r.status_code==200;dto.HealthReport.model_validate(r.json())


def test_health_not_ready():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app=FastAPI();state=HealthState('offline');app.include_router(create_router(state))
    with TestClient(app) as client:
        assert client.get('/health/ready').status_code==503
        assert client.get('/health/live').status_code==200
        state.initialized=state.accepting=True;state.storage_available=False
        assert client.get('/health/ready').status_code==503


def test_health_privacy():
    report=HealthState('offline',True,True).report().model_dump(mode='json')
    assert set(report)=={'status','mode','checks'}
    assert any(c['code']=='model' and c['status']=='not_configured' for c in report['checks'])


def test_lifecycle_detach_ready(tmp_path):
    s=scenario(tmp_path, 'detach 中文 space')
    with server(s) as result:
        dto.UpReceipt.model_validate(result.model_dump());assert lifecycle.ready(result.url)
    assert not lifecycle.ready(result.url)


def test_lifecycle_warm_preserves(tmp_path):
    s=scenario(tmp_path, 'warm')
    with server(s): (Path(s.data_dir)/'saved-state.json').write_text('{"version":7}')
    assert not (Path(s.data_dir)/'admin.sock').exists()
    with server(s): assert json.loads((Path(s.data_dir)/'saved-state.json').read_text())['version']==7


def test_lifecycle_port_conflict(tmp_path):
    s=scenario(tmp_path, 'port')
    with socket.socket() as other:
        other.bind(('127.0.0.1',s.port));other.listen()
        rejects(lambda:lifecycle.start(s,detach=True,permission_gate=synthetic_permission,argv_factory=worker_argv),RuntimeFailure,'port_in_use')
    assert not Path(s.data_dir).exists()


def test_lifecycle_init_failure(tmp_path):
    s=scenario(tmp_path, 'fail')
    rejects(lambda:lifecycle.start(s,detach=True,timeout=2,grace=.2,permission_gate=synthetic_permission,
        argv_factory=lambda *a:worker_argv(*a)+['--behavior','fail']),RuntimeFailure,'init_failed')
    assert not json.loads((Path(s.data_dir)/lifecycle.INSTANCE_FILE).read_text())['active']


def test_lifecycle_ready_timeout(tmp_path):
    s=scenario(tmp_path, 'timeout')
    rejects(lambda:lifecycle.start(s,detach=True,timeout=1,grace=.2,permission_gate=synthetic_permission,
        argv_factory=lambda *a:worker_argv(*a)+['--behavior','never-ready']),RuntimeFailure,'init_failed')
    rejects(lambda:lifecycle.instance(s.data_dir),RuntimeFailure,'not_ready')


def test_lifecycle_foreground_interrupt(tmp_path):
    env=dict(os.environ);env['PYTHONPATH']=str(ROOT/'src')
    for phase,signum in [('ready',signal.SIGINT),('starting',signal.SIGTERM)]:
        s=scenario(tmp_path, 'foreground_'+phase);p=config(s);log=Path(s.data_dir).parent/'foreground.log'
        metadata=Path(s.data_dir)/lifecycle.INSTANCE_FILE
        with log.open('wb') as f:
            child=subprocess.Popen([sys.executable,str(ROOT/'tests/support/runtime/foreground.py'),'--config',str(p)],
                env=env,cwd=str(ROOT),stdout=f,stderr=f,start_new_session=True)
            try:
                deadline=time.monotonic()+120
                while time.monotonic()<deadline:
                    if phase=='ready' and lifecycle.ready('http://127.0.0.1:'+str(s.port)): break
                    if phase=='starting' and metadata.exists(): break
                    assert child.poll() is None,log.read_text();time.sleep(.05)
                assert metadata.exists(),log.read_text()
                if phase=='ready': assert lifecycle.ready('http://127.0.0.1:'+str(s.port))
                value=json.loads(metadata.read_text())
                child.send_signal(signum);assert child.wait(timeout=8)==(0 if phase=='ready' else 1)
                assert not lifecycle.ready('http://127.0.0.1:'+str(s.port))
                assert identity(value['pid']) is None
                assert not json.loads(metadata.read_text())['active']
            finally:
                if child.poll() is None: child.terminate();child.wait(timeout=8)


def test_lifecycle_stop_identity(tmp_path):
    s=scenario(tmp_path, 'identity')
    with server(s) as receipt:
        metadata=Path(s.data_dir)/lifecycle.INSTANCE_FILE;value=json.loads(metadata.read_text());bad=dict(value,nonce='wrong_nonce');lifecycle.write_private(metadata,bad)
        rejects(lambda:lifecycle.stop(s.data_dir,permission_gate=synthetic_permission),RuntimeFailure,'not_ready')
        assert lifecycle.ready(receipt.url);lifecycle.write_private(metadata,value)


def test_lifecycle_child_tree(tmp_path):
    s=scenario(tmp_path, 'child')
    with server(s,argv_factory=lambda *a:worker_argv(*a)+['--behavior','child']):
        pid=json.loads((Path(s.data_dir)/'fixture-child.json').read_text())['pid'];assert identity(pid)
    assert identity(pid) is None


def test_lifecycle_real_gate(tmp_path):
    s=scenario(tmp_path, 'real-gate')
    Path(s.data_dir).parent.chmod(0o755)
    rejects(lambda:lifecycle.start(s,detach=True),RuntimeFailure,'unsafe_data_dir')
    assert not Path(s.data_dir).exists()


def test_admin_registry(tmp_path):
    ops=json.loads((ROOT/'contracts/http/operations.json').read_text())['management_operations']
    assert set(admin_cli.REGISTRY)=={x['operation'] for x in ops}
    s=scenario(tmp_path, 'registry')
    with server(s):
        for op in ops:
            payload=json.loads((ROOT/'contracts/auxiliary/examples'/op['request_type']/'valid.json').read_text())
            if op['operation']=='resource.register':
                source=Path(s.allowed_resource_roots[0])/'synthetic-resource.duckdb'
                source.write_bytes(b'synthetic fixture only')
                payload['absolute_path']=str(source)
            out=admin_cli.call(op['operation'],payload,data_dir=s.data_dir,workspace='w_demo',session_id='session_test',permission_gate=synthetic_permission)
            assert out['ok'];getattr(dto,op['response_type']).model_validate(out['data'])


def test_admin_unknown_input():
    rejects(lambda:admin_cli.validate_input('os.system',{}),RuntimeFailure,'invalid_contract')
    rejects(lambda:admin_cli.validate_input('workspace.create',{'workspace_id':'w','label':'x','kind':'private','owner':'forged'}),RuntimeFailure,'invalid_contract')
    rejects(lambda:admin_cli.validate_input('session.create',{'workspace_id':None,'identity_mode':'local_owner','actor_id':'forged'}),RuntimeFailure,'invalid_contract')


def test_admin_typed_response():
    good=json.loads((ROOT/'contracts/auxiliary/examples/WorkspaceReceipt/valid.json').read_text())
    bad=dict(good,secret_ref='injected')
    rejects(lambda:admin_cli.validate_reply('workspace.create',{'ok':True,'data':bad}),RuntimeFailure,'invalid_contract')
    dto.WorkspaceReceipt.model_validate(admin_cli.validate_reply('workspace.create',{'ok':True,'data':good})['data'])


def test_admin_not_ready(tmp_path):
    s=scenario(tmp_path, 'not-ready')
    rejects(lambda:admin_cli.call('workspace.create',{'workspace_id':'w','label':'x','kind':'private'},data_dir=s.data_dir,permission_gate=synthetic_permission),RuntimeFailure,'not_ready')
    with server(s):
        real_run=subprocess.run;calls=[]
        def ipc_timeout(argv,**kwargs):
            if 'openbi.runtime.ipc_client' in argv:
                calls.append(argv)
                raise subprocess.TimeoutExpired('private-command',7,output='private-response')
            return real_run(argv,**kwargs)
        with patch('subprocess.run',side_effect=ipc_timeout):
            error=rejects(lambda:admin_cli.call('workspace.create',{'workspace_id':'w','label':'x','kind':'private'},
                data_dir=s.data_dir,permission_gate=synthetic_permission),RuntimeFailure,'not_ready')
        assert len(calls)==1
        assert 'private-response' not in json.dumps(error.envelope())


def test_admin_ipc_nonce_uid(tmp_path):
    s=scenario(tmp_path, 'nonce')
    with server(s):
        meta=Path(s.data_dir)/lifecycle.INSTANCE_FILE;value=json.loads(meta.read_text())
        # Exercise actual storage-compatible wire nonce rejection without changing owned process identity.
        from openbi.runtime.ipc_client import exchange
        env=dict(os.environ);env['PYTHONPATH']=str(ROOT/'src')
        msg={'operation':'workspace.create','input':{'workspace_id':'w','label':'x','kind':'private'},'instance_nonce':'wrong','session_id':None,'workspace_id':None}
        code='import json;from openbi.runtime.ipc_client import exchange;print(json.dumps(exchange('+repr(msg)+')))'
        r=subprocess.run([sys.executable,'-c',code],env=env,cwd=s.data_dir, text=True, capture_output=True, timeout=30)
        assert json.loads(r.stdout)['error']['code']=='access_denied'
        with patch('openbi.runtime.ipc_client.peer_uid',return_value=os.geteuid()+1):
            old=Path.cwd()
            try:
                os.chdir(s.data_dir);rejects(lambda:exchange(dict(msg,instance_nonce=value['nonce'])),RuntimeFailure,'access_denied')
            finally:os.chdir(old)


def test_admin_private_output(tmp_path):
    s=scenario(tmp_path, 'credentials')
    with server(s):
        payload={'workspace_id':'w_demo','identity_mode':'synthetic','actor_id':'reader_a'}
        out=admin_cli.call('session.create',payload,data_dir=s.data_dir,permission_gate=synthetic_permission)
        assert out['ok'] and 'synthetic_fixture_cookie' not in json.dumps(out)
        target=Path(s.data_dir)/'copy-session.json'
        admin_cli.credentials_output(Path(s.data_dir)/'secrets'/(out['data']['session_file_ref']+'.json'),target,permission_gate=synthetic_permission)
        assert target.stat().st_mode & 0o077==0


def test_admin_resource_path_rejected(tmp_path):
    s=scenario(tmp_path, 'admin-path')
    rejects(lambda:s.authorize_resource(str(tmp_path/'outside.csv')))
    rejects(lambda:admin_cli.call('resource.register',{},data_dir=s.data_dir),RuntimeFailure,'invalid_contract')


def test_browser_fixture_cleanup(tmp_path):
    s=scenario(tmp_path, 'browser')
    with browser_server(s) as result: assert lifecycle.ready(result['base_url'])
    assert not lifecycle.ready(result['base_url'])
    try:
        with browser_server(s) as result: raise KeyboardInterrupt()
    except KeyboardInterrupt: pass
    assert not lifecycle.ready(result['base_url'])


def test_browser_fixture_session(tmp_path):
    class Context:
        def add_cookies(self,v):self.cookies=v
        def set_extra_http_headers(self,v):self.headers=v
    p=tmp_path/'browser-session.json';lifecycle.write_private(p,{'session_id':'session_test','cookie_token':'synthetic_cookie','csrf_token':'synthetic_csrf','expires_at':'2027-01-01T00:00:00Z'})
    context=Context();out=browser_session(context,p,'http://127.0.0.1:18080')
    assert context.cookies[0]['httpOnly'] and context.cookies[0]['sameSite']=='Strict'
    rejects(lambda:browser_session(Context(),p,'https://untrusted.invalid'),ValueError)
    assert context.headers['X-CSRF-Token']=='synthetic_csrf' and 'synthetic_cookie' not in json.dumps(out)


def test_admin_deadline_slow(tmp_path):ipc_native.slow(tmp_path)


def test_admin_deadline_expiry(tmp_path):ipc_native.expiry(tmp_path)


def test_admin_deadline_invalid(tmp_path):ipc_native.invalid(tmp_path)


def test_admin_deadline_child(tmp_path):ipc_native.child_arguments(tmp_path)


def test_admin_deadline_nonce(tmp_path):ipc_native.nonce(tmp_path)


def test_admin_deadline_total(tmp_path):ipc_native.total(tmp_path)


def test_admin_deadline_cli(tmp_path):ipc_native.cli(tmp_path)


def test_defaults_settings_roundtrip(tmp_path):
    s = scenario(tmp_path, "settings_roundtrip")
    assert RuntimeSettings.from_mapping(s.to_mapping()) == s
    assert s.query.max_rows == 1000 and s.query.max_bytes == 2097152
    assert s.model.max_attempts == 2 and s.import_limits.bytes == 5242880



def test_defaults_settings_strict(tmp_path):
    s = scenario(tmp_path, "settings_strict").to_mapping()
    for field, value in [('port',True),('port','18080'),('mode','auto'),('data_dir','relative')]:
        bad = copy.deepcopy(s); bad[field] = value
        rejects(lambda: RuntimeSettings.from_mapping(bad), SettingsError)
    for location in ('root','query','model','import_limits'):
        bad = copy.deepcopy(s); target = bad if location == 'root' else bad[location]; target['unknown']=1
        rejects(lambda: RuntimeSettings.from_mapping(bad), SettingsError)


def test_defaults_settings_projection(tmp_path):
    s = scenario(tmp_path, "settings_projection").to_mapping()
    s['model']['providers']=[{'provider_id':'provider_demo','base_url':'https://example.invalid/v1',
                             'model':'placeholder','auth':'bearer','secret_ref':'private_ref'}]
    obj = RuntimeSettings.from_mapping(s)
    public = json.dumps(obj.public_view())
    for token in ('private_ref','secret_ref','example.invalid',obj.data_dir,'host','data_dir'):
        assert token not in public
    bad = copy.deepcopy(s); bad['model']['providers'][0]['api_key']='forbidden'
    rejects(lambda: RuntimeSettings.from_mapping(bad), SettingsError)
    bad = copy.deepcopy(s); bad['model']['providers'][0]['base_url']='https://user:pass@example.invalid'
    rejects(lambda: RuntimeSettings.from_mapping(bad), SettingsError)


def test_defaults_settings_boundaries(tmp_path):
    s = scenario(tmp_path, "settings_boundaries")
    inputs = Path(s.allowed_resource_roots[0]); inputs.mkdir(exist_ok=True)
    assert s.authorize_resource(str(inputs/'data.csv')) == str(inputs/'data.csv')
    rejects(lambda: s.authorize_resource(str(inputs.parent/'sibling.csv')), SettingsError)
    link = inputs/'escape'
    if not link.exists() and not link.is_symlink(): link.symlink_to(inputs.parent)
    rejects(lambda: s.authorize_resource(str(link/'file.csv')), SettingsError)
    s.check_cli(mode='offline', data_dir=s.data_dir)
    rejects(lambda: s.check_cli(mode='live'), SettingsError)
    rejects(lambda: s.check_cli(data_dir=str(inputs)), SettingsError)


def test_health_ready_openapi_503():
    app=FastAPI();app.include_router(create_router(HealthState('offline')))
    responses=app.openapi()['paths']['/health/ready']['get']['responses']
    operations=json.loads((ROOT/'contracts/http/operations.json').read_text())['operations']
    contract=next(x for x in operations if x['operation_id']=='health_ready')
    assert contract['error_response_overrides']['503']=='HealthReport'
    for code in ('200','503'):
        assert responses[code]['content']['application/json']['schema']['$ref']=='#/components/schemas/HealthReport'
    model=dto.HealthReport.model_json_schema();model.pop('$defs',None)
    model=json.loads(json.dumps(model).replace('#/$defs/','#/components/schemas/'))
    assert app.openapi()['components']['schemas']['HealthReport']==model


def test_health_ready_not_ready_dto():
    state=HealthState('offline');router=create_router(state)
    endpoint=next(r.endpoint for r in router.routes if r.path=='/health/ready')
    response=endpoint();assert response.status_code==503
    assert dto.HealthReport.model_validate_json(response.body).status=='not_ready'
    state.initialized=state.accepting=True
    response=endpoint();assert response.status_code==200
    assert dto.HealthReport.model_validate_json(response.body).status=='ready'


def extensions_equal(actual, expected):
    # Independent E7 oracle: only absent registered null values are equivalent.
    if isinstance(expected, dict):
        return (isinstance(actual,dict) and not set(actual)-set(expected)
                and all((key not in actual and value is None) or
                        (key in actual and extensions_equal(actual[key],value))
                        for key,value in expected.items()))
    return type(actual) is type(expected) and actual == expected


def test_health_extensions_match_registry():
    app=FastAPI();app.include_router(create_router(HealthState('offline'))); schema=app.openapi()
    operations=json.loads((ROOT/'contracts/http/operations.json').read_text())['operations']
    for op in operations:
        if op['owner']!='runtime':continue
        actual=schema['paths'][op['path']][op['method'].lower()]
        assert actual['operationId']==op['operation_id']
        for field in ('owner','auth','privacy'):
            assert extensions_equal(actual['x-openbi-'+field],op[field]), (op['operation_id'],field)


def test_health_extensions_allow_omitted_null():
    expected={'mode':'public_health','action':None,'cookie':False}
    assert extensions_equal({'mode':'public_health','cookie':False},expected)
    assert not extensions_equal({'mode':'public_health'},expected)
    assert not extensions_equal({'mode':'public_health','cookie':True},expected)
    assert not extensions_equal({'mode':'public_health','action':'query','cookie':False},expected)
    assert not extensions_equal({'mode':'public_health','cookie':False,'extra':None},expected)


def test_health_ready_503_dto():
    state=HealthState('offline');app=FastAPI();app.include_router(create_router(state))
    with TestClient(app) as client:
        reply=client.get('/health/ready');assert reply.status_code==503
        assert dto.HealthReport.model_validate(reply.json()).status=='not_ready'
        assert client.get('/health/live').status_code==200
        state.initialized=state.accepting=True
        assert client.get('/health/ready').status_code==200
