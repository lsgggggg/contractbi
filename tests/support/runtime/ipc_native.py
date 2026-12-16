"""Real storage socket/dispatcher/repository and real runtime transport subprocess probes."""
from contextlib import contextmanager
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

ROOT=Path(__file__).resolve().parents[3]
sys.path.append(str(ROOT/'src'))
from openbi.runtime import admin_cli, ipc_client, isolated, lifecycle
from openbi.runtime.ipc_deadline import bounded_timeout, DEFAULT_TIMEOUT_SECONDS, MAX_TIMEOUT_SECONDS
from openbi.runtime.processes import OwnedProcess, identity
from openbi.runtime.errors import RuntimeFailure
from openbi.domain import contracts as dto

@contextmanager
def native_server(run, *, delay=0, dribble=False):
    run=Path(run);run.mkdir(parents=True,exist_ok=True)
    with isolated.lease() as lease:
        assert lease.check()['used_bytes']+2_000_000<isolated.MAX_BYTES
        data=lease.path/'state';data.mkdir(mode=0o700)
        nonce=secrets.token_hex(24)
        argv=[sys.executable,'-B',str(Path(__file__).resolve()),'--data-dir',str(data),'--instance-nonce',nonce,'--delay',str(delay)]
        if dribble:argv+=['--dribble']
        with (run/'server.stdout').open('wb') as out,(run/'server.stderr').open('wb') as err:
            child=subprocess.Popen(argv,env=dict(os.environ),stdout=out,stderr=err,start_new_session=True)
            owned=None
            try:
                deadline=time.monotonic()+120
                while not (data/lifecycle.INSTANCE_FILE).exists():
                    assert child.poll() is None,(run/'server.stderr').read_text()
                    assert time.monotonic()<deadline,'native IPC fixture startup deadline'
                    time.sleep(.05)
                doc,owned=lifecycle.instance(data);assert owned.pid==child.pid
                yield data,nonce,child.pid
            finally:
                if owned is not None:assert owned.stop(grace=10)
                elif child.poll() is None:
                    os.killpg(child.pid,signal.SIGTERM)
                try:child.wait(timeout=12)
                except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
                assert identity(child.pid) is None
                (run/'server-process.json').write_text(json.dumps({'pid':child.pid,'raw_exit':child.returncode,'owned_child_gone':True})+'\n')

def payload(name):return {'workspace_id':name,'label':'Native IPC deadline fixture','kind':'private'}

def captured_call(data, value, **kwargs):
    native=subprocess.Popen;children=[];started=time.monotonic()
    def launch(argv,*args,**options):
        child=native(argv,*args,**options)
        if 'openbi.runtime.ipc_client' in argv:children.append((child,list(argv)))
        return child
    with patch.object(subprocess,'Popen',side_effect=launch):
        try:reply=admin_cli.call('workspace.create',value,data_dir=data,**kwargs)
        except RuntimeFailure as error:reply=error.envelope()
    elapsed=time.monotonic()-started
    assert len(children)==1
    child,argv=children[0];assert child.poll() is not None and identity(child.pid) is None
    return reply,{'elapsed':elapsed,'client_pid':child.pid,'client_raw_exit':child.returncode,'child_gone':True,'argv':argv}

def write(run,name,proof):
    path=Path(run)/(name+'.json');path.write_text(json.dumps(proof,indent=2)+'\n')

def slow(run):
    with native_server(Path(run)/'slow',delay=6) as (data,nonce,pid):
        reply,proof=captured_call(data,payload('w_slow'),timeout=15)
        assert reply['ok'] and dto.WorkspaceReceipt.model_validate(reply['data']).workspace_id=='w_slow'
        assert proof['elapsed']>5 and proof['elapsed']<17
        assert proof['argv'][-2:]==['--timeout-seconds','15.0']
        write(run,'slow-proof',dict(proof,ok=True,delay_seconds=6,timeout_seconds=15))

def expiry(run):
    with native_server(Path(run)/'expiry',delay=3.5) as (data,nonce,pid):
        reply,proof=captured_call(data,payload('w_expiry'),timeout=2)
        assert not reply['ok'] and reply['error']['code']=='not_ready'
        assert proof['elapsed']<6
        write(run,'expiry-proof',dict(proof,error_code='not_ready',delay_seconds=3.5,timeout_seconds=2))

def invalid(run):
    values=[None,True,False,0,-1,float('inf'),float('-inf'),float('nan'),121,'60',10**1000]
    for value in values:
        for call in [lambda:bounded_timeout(value),lambda:admin_cli.call('workspace.create',payload('w_invalid'),data_dir=Path(run)/'absent',timeout=value)]:
            try:call()
            except RuntimeFailure as error:assert error.code=='invalid_contract' and error.exit_code==3
            else:raise AssertionError('invalid deadline accepted')
    assert bounded_timeout(120)==120 and bounded_timeout(.5)==.5 and DEFAULT_TIMEOUT_SECONDS==5 and MAX_TIMEOUT_SECONDS==120
    write(run,'invalid-proof',{'invalid_values':len(values),'default':5,'maximum':120})

def child_arguments(run):
    records=[]
    for value in ['0','-1','nan','inf','121','invalid']:
        result=subprocess.run([sys.executable,'-B','-m','openbi.runtime.ipc_client','--timeout-seconds',value],cwd=run,input='{}\n',text=True,capture_output=True,timeout=30)
        assert result.returncode==3 and json.loads(result.stdout)['error']['code']=='invalid_contract'
        records.append({'argument':value,'raw_exit':result.returncode,'error_code':'invalid_contract'})
    write(run,'child-arguments-proof',records)

def nonce(run):
    with native_server(Path(run)/'nonce') as (data,correct,pid):
        message={'operation':'workspace.create','input':payload('w_nonce'),'instance_nonce':'wrong','session_id':None,'workspace_id':None}
        result=subprocess.run([sys.executable,'-B','-m','openbi.runtime.ipc_client','--timeout-seconds','15'],cwd=data,input=json.dumps(message)+'\n',capture_output=True,text=True,timeout=20)
        assert result.returncode==0 and json.loads(result.stdout)['error']['code']=='access_denied'
        write(run,'nonce-proof',{'native_peer_uid':True,'nonce_rejected':True,'raw_exit':result.returncode})

def total(run):
    with native_server(Path(run)/'total',dribble=True) as (data,nonce,pid):
        reply,proof=captured_call(data,payload('w_total'),timeout=2)
        assert not reply['ok'] and reply['error']['code']=='not_ready'
        assert proof['elapsed']<6
        write(run,'total-proof',dict(proof,error_code='not_ready',partial_response_does_not_reset_deadline=True))

def cli(run):
    with native_server(Path(run)/'cli',delay=6) as (data,nonce,pid):
        file=Path(run)/'cli-input.json';file.write_text(json.dumps(payload('w_cli'))+'\n')
        argv=[sys.executable,'-B','-m','openbi.runtime.cli','workspace','create','--data-dir',str(data),'--input',str(file),'--timeout-seconds','15','--json']
        result=subprocess.run(argv,cwd=run,input='',capture_output=True,text=True,timeout=22)
        assert result.returncode==0 and json.loads(result.stdout)['ok'],result.stdout+result.stderr
    for value in ('0','nan','inf','121'):
        result=subprocess.run([sys.executable,'-B','-m','openbi.runtime.cli','workspace','create','--data-dir',str(Path(run)/'absent'),'--input',str(Path(run)/'absent.json'),'--timeout-seconds',value,'--json'],cwd=run,input='',capture_output=True,text=True,timeout=30)
        assert result.returncode==3 and json.loads(result.stdout)['error']['code']=='invalid_contract'
    write(run,'cli-proof',{'slow_real_management_cli':True,'invalid_deadlines_fail_before_input_read':True,'default_seconds':5})

CASES={'slow':slow,'expiry':expiry,'invalid':invalid,'child_arguments':child_arguments,'nonce':nonce,'total':total,'cli':cli}

def server_main():
    import argparse
    from openbi.api.state.admin_ipc import AdminDispatcher, AdminSocket
    from openbi.policy.identity import InstallationIdentity, PermissionGate
    from openbi.policy.session import FileSecretStore, SessionService
    from openbi.policy import Authorizer,PolicyService
    from openbi.storage import Database
    from openbi.workspace import WorkspaceService
    p=argparse.ArgumentParser();p.add_argument('--data-dir',required=True);p.add_argument('--instance-nonce',required=True);p.add_argument('--delay',type=float,default=0);p.add_argument('--dribble',action='store_true');a=p.parse_args()
    data=Path(a.data_dir);PermissionGate().require(data);db=Database(data,allowed_root=data.parent)
    actor='runtime_owner';workspaces=WorkspaceService(db,actor);original=workspaces.create_workspace
    def delayed(request,operator):
        time.sleep(a.delay);return original(request,operator)
    workspaces.create_workspace=delayed
    auth=Authorizer(db);sessions=SessionService(db,actor,FileSecretStore(db));dispatcher=AdminDispatcher(InstallationIdentity(actor,a.instance_nonce),workspaces,sessions,PolicyService(db,auth),auth)
    transport=AdminSocket(db,dispatcher);native_socket=transport.socket
    if a.dribble:
        class Connection:
            def __init__(self,c):self.c=c
            def __getattr__(self,k):return getattr(self.c,k)
            def __enter__(self):return self
            def __exit__(self,*args):self.c.close()
            def sendall(self,blob):
                for start in range(0,len(blob),16):self.c.sendall(blob[start:start+16]);time.sleep(.4)
        class Listener:
            def __getattr__(self,k):return getattr(native_socket,k)
            def accept(self):c,address=native_socket.accept();return Connection(c),address
        transport.socket=Listener()
    stopped=False
    def stop(*args):
        nonlocal stopped
        stopped=True
    signal.signal(signal.SIGTERM,stop);native_socket.settimeout(.25)
    lifecycle.write_private(data/lifecycle.INSTANCE_FILE,{'instance_id':'runtime_deadline_fixture','pid':os.getpid(),'started':identity(os.getpid()),'nonce':a.instance_nonce,'url':'http://127.0.0.1:1','mode':'offline','bootstrap_file_ref':'fixture_bootstrap','active':True})
    try:
        while not stopped:
            try:transport.handle_once()
            except socket.timeout:pass
    finally:
        transport.close();transport.path.unlink(missing_ok=True);db.close()

if __name__=='__main__':server_main()
