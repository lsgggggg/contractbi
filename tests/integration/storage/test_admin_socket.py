"""Synthetic transport tests; mocked isolation is never real privacy evidence."""
from concurrent.futures import ThreadPoolExecutor
from storage.runtime_budget import client_argv, IPC_PROCESS_TIMEOUT_SECONDS
from pathlib import Path
import json
import os
import socket
import stat
import subprocess
import sys
import pytest
from openbi.api.state import admin_ipc
from openbi.api.state.admin_ipc import AdminDispatcher, AdminSocket
from openbi.policy.identity import InstallationIdentity, PermissionGate
from openbi.storage.errors import StateError
from storage.fixtures import build_state


def dispatcher(state, *, uid=None):
    identity=InstallationIdentity('owner1','synthetic_nonce',uid=uid)
    return AdminDispatcher(identity,state.workspace,state.sessions,state.policies,state.auth)


def exchange(transport, message):
    # Consume the actual runtime cwd-relative client, in its own process.
    transport.socket.settimeout(IPC_PROCESS_TIMEOUT_SECONDS)
    with ThreadPoolExecutor(max_workers=1) as pool:
        accepted=pool.submit(transport.handle_once)
        result=subprocess.run(client_argv(sys.executable),
            cwd=transport.db.data_dir,env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[3]/'src')},
            input=json.dumps(message)+'\n',text=True,capture_output=True,timeout=IPC_PROCESS_TIMEOUT_SECONDS)
        accepted.result(timeout=IPC_PROCESS_TIMEOUT_SECONDS)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)


def message(nonce='synthetic_nonce', name='w_long_path'):
    return {'operation':'workspace.create','input':{'workspace_id':name,'label':'synthetic','kind':'private'},
            'instance_nonce':nonce,'session_id':None,'workspace_id':None}


def test_long_unicode_socket_runtime_client_cwd_and_identity(tmp_path,monkeypatch,record_property):
    root=tmp_path/('长目录'*25);root.mkdir(mode=0o700)
    state=build_state(root)
    # Test proof only; production still calls the real gate before and after bind.
    checks=[]
    monkeypatch.setattr(PermissionGate,'require',lambda self,path:checks.append(path))
    before=Path.cwd()
    def forbidden(*args,**kwargs):raise AssertionError('parent cwd must never change')
    monkeypatch.setattr(os,'chdir',forbidden);monkeypatch.setattr(os,'fchdir',forbidden)
    transport=None
    try:
        transport=AdminSocket(state.db,dispatcher(state))
        assert len(os.fsencode(transport.path))>108
        assert stat.S_ISSOCK(transport.path.stat().st_mode)
        assert stat.S_IMODE(transport.path.stat().st_mode)==0o600
        assert transport.path.stat().st_uid==os.geteuid() and len(checks)==2
        assert exchange(transport,message())['data']['owner_actor_id']=='owner1'
        assert exchange(transport,message('wrong','w_wrong_nonce'))['error']['code']=='access_denied'
        transport.dispatcher=dispatcher(state,uid=os.geteuid()+1)
        assert exchange(transport,message(name='w_wrong_uid'))['error']['code']=='access_denied'
        assert Path.cwd()==before
        record_property('socket_path_bytes',len(os.fsencode(transport.path)))
        record_property('parent_cwd_unchanged',True)
        record_property('transport','runtime ipc_client with native peer UID; synthetic isolation proof only')
    finally:
        if transport:transport.close()
        state.db.close()


def test_socket_isolation_rejection_before_bind(state,monkeypatch):
    def reject(self,path):raise StateError('unsafe_data_dir')
    def forbidden(*args,**kwargs):raise AssertionError('binder must not start')
    monkeypatch.setattr(PermissionGate,'require',reject)
    monkeypatch.setattr(admin_ipc.subprocess,'run',forbidden)
    with pytest.raises(StateError,match='unsafe_data_dir'):AdminSocket(state.db,dispatcher(state))
    assert not (state.db.data_dir/'admin.sock').exists()


def test_socket_directory_replacement_rejected(state,monkeypatch):
    monkeypatch.setattr(PermissionGate,'require',lambda self,path:None)
    original=admin_ipc.subprocess.run
    channels=[];factory=socket.socket
    def capture(*args,**kwargs):
        value=factory(*args,**kwargs);channels.append(value);return value
    def replace(*args,**kwargs):
        result=original(*args,**kwargs)
        state.db.data_dir.rename(state.db.data_dir.with_name('retained-original'))
        state.db.data_dir.mkdir(mode=0o700)
        return result
    monkeypatch.setattr(admin_ipc.socket,'socket',capture)
    monkeypatch.setattr(admin_ipc.subprocess,'run',replace)
    with pytest.raises(StateError,match='unsafe_data_dir'):AdminSocket(state.db,dispatcher(state))
    assert channels and all(c.fileno()==-1 for c in channels)
    assert not (state.db.data_dir/'admin.sock').exists()


def test_socket_existing_path_preserved(state,monkeypatch):
    monkeypatch.setattr(PermissionGate,'require',lambda self,path:None)
    path=state.db.data_dir/'admin.sock';path.write_bytes(b'existing-instance-marker')
    with pytest.raises(StateError,match='not_ready'):AdminSocket(state.db,dispatcher(state))
    assert path.read_bytes()==b'existing-instance-marker'
