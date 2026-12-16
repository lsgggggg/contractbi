"""Native privacy probes; isolated data is leased, proof files stay in package evidence."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import ctypes
import json
import os
import secrets
import shutil
import socket
import stat
import subprocess
import sys
from storage.runtime_budget import client_argv, IPC_PROCESS_TIMEOUT_SECONDS
from storage.second_identity import (PrivateObject, SecondIdentityUnavailable,
    probe as second_identity_probe, selected_identity)
from openbi.runtime.isolated import lease,diagnostic,IsolationError
from openbi.policy.identity import PermissionGate,InstallationIdentity
from openbi.policy.session import FileSecretStore,SessionService
from openbi.policy import Authorizer,PolicyService
from openbi.storage import Database
from openbi.storage.errors import StateError
from openbi.workspace import WorkspaceService
from openbi.api.state.admin_ipc import AdminDispatcher,AdminSocket

PRODUCT=Path(__file__).resolve().parents[3]
NATIVE_CASES={'storage-ENV-PRIVACY':'privacy','storage-ENV-ACL-EMPTY':'empty',
    'storage-ENV-ACL-LIFECYCLE':'lifecycle','storage-ENV-ACL-MISSING':'missing',
    'storage-ENV-ACL-REPLACED':'replaced','storage-ENV-SECOND-IDENTITY':'second_identity'}


def capability(runtime):
    folder=Path(os.environ['OPENBI_EVIDENCE_DIR'])/'R4/runtime-capabilities'
    folder.mkdir(parents=True,exist_ok=True)
    file=folder/(runtime.path.name+'.json')
    file.write_text(json.dumps(runtime.capability(),indent=2)+'\n')
    return file


def available():
    result=diagnostic()
    if result['status']!='PASS':return {'reason':'isolated_runtime_unavailable','root_status':result['status']}
    if not os.environ.get('OPENBI_ISOLATED_RUNTIME_ROOT'):
        return {'reason':'isolated_runtime_not_exported'}
    return None


def bounded(runtime):
    proof=runtime.check()
    # This fixture creates a small twelve-table DB and at most two credentials.
    # Reserve the shared aggregate budget before any native fixture creation.
    if proof['used_bytes']+2_000_000>proof['maximum_bytes']:raise IsolationError('resource_limit')
    return proof


def object_proof(path,reference,mode=None):
    before=path.lstat();acl=PermissionGate.acl_state(path);after=path.lstat()
    assert not stat.S_ISLNK(after.st_mode)
    assert (before.st_dev,before.st_ino)==(after.st_dev,after.st_ino)
    assert after.st_uid==os.geteuid() and acl['status']=='empty'
    if mode is not None:assert stat.S_IMODE(after.st_mode)==mode
    return {'object_ref':reference,'device_id':after.st_dev,'inode':after.st_ino,
        'mode':oct(stat.S_IMODE(after.st_mode)),'owner_uid':after.st_uid,'owner_gid':after.st_gid,
        'owner_matches':True,'acl':acl,'identity_consistent':True}


def exchange(transport,message):
    transport.socket.settimeout(IPC_PROCESS_TIMEOUT_SECONDS)
    with ThreadPoolExecutor(max_workers=1) as pool:
        accepted=pool.submit(transport.handle_once)
        result=subprocess.run(client_argv(sys.executable),
            cwd=transport.db.data_dir,env={**os.environ,'PYTHONPATH':str(PRODUCT/'src')},
            input=json.dumps(message)+'\n',text=True,capture_output=True,timeout=IPC_PROCESS_TIMEOUT_SECONDS)
        accepted.result(timeout=IPC_PROCESS_TIMEOUT_SECONDS)
    assert result.returncode==0
    return json.loads(result.stdout)


def privacy(runtime):
    state=runtime.path/'state';state.mkdir(mode=0o700)
    gate=PermissionGate();state_proof=gate.require(state)
    database=Database(state,allowed_root=runtime.path);transport=None
    try:
        store=FileSecretStore(database);sessions=SessionService(database,'privacy_owner',store)
        token=sessions.provision_bootstrap();issued=sessions.exchange_bootstrap(token)
        assert sessions.authenticate(issued.credentials.cookie_token,csrf=issued.credentials.csrf_token)==issued.file_ref
        assert store.get(issued.file_ref)==issued.credentials
        try:sessions.exchange_bootstrap(token)
        except StateError as error:assert error.code=='access_denied'
        else:raise AssertionError('bootstrap reused')
        objects=[object_proof(state,'data/state',0o700),object_proof(database.path,'data/state.sqlite3'),
            object_proof(store.directory,'data/secrets',0o700),
            object_proof(store.directory/'bootstrap.json','data/secrets/bootstrap',0o600),
            object_proof(store.directory/(issued.file_ref+'.json'),'data/secrets/session',0o600)]
        identity=InstallationIdentity('privacy_owner',secrets.token_urlsafe(32))
        dispatcher=AdminDispatcher(identity,WorkspaceService(database,'privacy_owner'),sessions,
            PolicyService(database,Authorizer(database)),Authorizer(database))
        before=Path.cwd();transport=AdminSocket(database,dispatcher)
        objects.append(object_proof(transport.path,'data/admin.sock',0o600))
        assert stat.S_ISSOCK(transport.path.lstat().st_mode)
        message={'operation':'workspace.create','input':{'workspace_id':'w_privacy','label':'native privacy fixture','kind':'private'},
            'instance_nonce':identity.instance_nonce,'session_id':None,'workspace_id':None}
        assert exchange(transport,message)['ok']
        message['instance_nonce']='invalid_nonce';assert exchange(transport,message)['error']['code']=='access_denied'
        message['instance_nonce']=identity.instance_nonce
        dispatcher.identity=InstallationIdentity('privacy_owner',identity.instance_nonce,uid=os.geteuid()+1)
        assert exchange(transport,message)['error']['code']=='access_denied'
        left,right=socket.socketpair()
        try:
            peer=identity.from_socket(left,identity.instance_nonce)
            assert peer.uid==os.geteuid()
        finally:
            left.close();right.close()
        assert Path.cwd()==before
        assert all(p['device_id']==state_proof['device_id'] for p in objects)
        return {'effective_isolation':True,'state':state_proof,'objects':objects,
            'native_peer_uid':peer.uid,'wrong_nonce_rejected':True,'wrong_expected_uid_rejected':True,
            'bootstrap_single_use':True,'session_authenticate':True,'parent_cwd_unchanged':True,
            'state_file_protection':'private parent directory; file mode observed separately',
            'second_user_read':'NOT_EXECUTED'}
    finally:
        if transport:transport.close()
        database.close()


def empty(runtime):
    directory=runtime.path/'empty';directory.mkdir(mode=0o700)
    file=runtime.write_bytes('nonsecret',b'native ACL fixture')
    assert PermissionGate().require(directory)['effective_isolation']
    return {'directory':object_proof(directory,'runtime/empty',0o700),
        'file':object_proof(file,'runtime/nonsecret',0o600)}


def lifecycle(runtime):
    if sys.platform=='linux':
        from storage.linux_acl import lifecycle as native_lifecycle
        return native_lifecycle(runtime,object_proof)
    chmod=shutil.which('chmod')
    if chmod is None:raise IsolationError('native_acl_tool_unavailable')
    directory=runtime.path/'acl-directory';directory.mkdir(mode=0o700)
    file=runtime.write_bytes('acl-file',b'nonsecret ACL lifecycle')
    observed=[]
    for subject,mode in [(directory,0o700),(file,0o600)]:
        initial=subject.lstat()
        assert PermissionGate.acl_state(subject)['status']=='empty'
        try:
            subprocess.run([chmod,'+a','everyone allow read',str(subject)],check=True,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
            subject.chmod(mode)
            added=PermissionGate.acl_state(subject);assert added['status']=='extended' and added['entries']>0
            if subject.is_dir():
                try:PermissionGate().require(subject)
                except StateError as error:assert error.code=='unsafe_data_dir'
                else:raise AssertionError('extended directory accepted')
            else:
                try:object_proof(subject,'runtime/acl-file',mode)
                except AssertionError:pass
                else:raise AssertionError('extended file accepted')
        finally:
            subprocess.run([chmod,'-N',str(subject)],check=True,stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
        cleared=PermissionGate.acl_state(subject);assert cleared['status']=='empty'
        if subject.is_dir():assert PermissionGate().require(subject)['effective_isolation']
        final=subject.lstat();assert (initial.st_dev,initial.st_ino)==(final.st_dev,final.st_ino)
        observed.append({'object_ref':'runtime/directory' if subject.is_dir() else 'runtime/file',
            'mode':oct(stat.S_IMODE(final.st_mode)),'added_acl':added,'extended_acl_refused':True,
            'cleared_acl':cleared,'recovered':True,'inode_unchanged':True})
    return {'native_chmod_acl_lifecycle':observed}


def missing(runtime):
    path=runtime.path/'does-not-exist'
    assert PermissionGate.acl_state(path)['status']=='unknown'
    try:PermissionGate().require(path)
    except StateError as error:assert error.code=='unsafe_data_dir'
    else:raise AssertionError('missing object accepted')
    return {'missing_object_refused':True,'acl':'unknown'}


def replaced(runtime):
    if sys.platform=='linux':
        from storage.linux_acl import replaced as native_replaced
        return native_replaced(runtime)
    path=runtime.path/'subject';path.mkdir(mode=0o700);before=path.lstat()
    original=ctypes.CDLL;libc=original(None,use_errno=True)
    libc.acl_get_file.argtypes=[ctypes.c_char_p,ctypes.c_int];libc.acl_get_file.restype=ctypes.c_void_p
    calls=[]
    class Call:
        def __call__(self,*args):
            result=libc.acl_get_file(*args);code=ctypes.get_errno();calls.append(code)
            path.rename(runtime.path/('retained-'+str(len(calls))));path.mkdir(mode=0o700)
            ctypes.set_errno(code)
            return result
    class Library:
        acl_get_file=Call()
        def __getattr__(self,name):return getattr(libc,name)
    # Synchronize a real filesystem replacement after the real native ACL call.
    # No native result, errno, UID, mode or effective permission is fabricated.
    with patch('ctypes.CDLL',return_value=Library()):
        proof=PermissionGate.acl_state(path)
        try:PermissionGate().require(path)
        except StateError as error:assert error.code=='unsafe_data_dir'
        else:raise AssertionError('replaced object accepted by gate')
    after=path.lstat()
    assert calls and (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino)
    assert proof['status']=='unknown'
    return {'native_acl_errno':calls[0],'before_inode':before.st_ino,'after_inode':after.st_ino,
        'replaced_object_refused':True,'acl':proof,
        'synchronization':'test hook after real libc ACL call and before final lstat'}


def second_identity(runtime):
    identity=selected_identity()
    # Exercise the same short-address strategy required by native admin IPC.
    state=runtime.path/('state-'+secrets.token_hex(42));state.mkdir(mode=0o700)
    gate=PermissionGate();gate.require(state)
    database=Database(state,allowed_root=runtime.path);transport=None
    try:
        store=FileSecretStore(database);sessions=SessionService(database,'privacy_owner',store)
        token=sessions.provision_bootstrap();issued=sessions.exchange_bootstrap(token)
        installation=InstallationIdentity('privacy_owner',secrets.token_urlsafe(32))
        dispatcher=AdminDispatcher(installation,WorkspaceService(database,'privacy_owner'),sessions,
            PolicyService(database,Authorizer(database)),Authorizer(database))
        transport=AdminSocket(database,dispatcher)
        assert len(os.fsencode(transport.path))>108
        objects=(PrivateObject(state,'data/state','directory',(0o700,)),
            PrivateObject(database.path,'data/state_database','file',(0o600,0o644)),
            PrivateObject(store.directory,'data/secrets','directory',(0o700,)),
            PrivateObject(store.directory/'bootstrap.json','data/bootstrap','file',(0o600,)),
            PrivateObject(store.directory/(issued.file_ref+'.json'),'data/session','file',(0o600,)),
            PrivateObject(transport.path,'data/admin_socket','socket',(0o600,)))
        details=second_identity_probe(state,objects,identity,gate=gate,
            acl_state=PermissionGate.acl_state,control_parent=runtime.path)
        assert sessions.authenticate(issued.credentials.cookie_token,csrf=issued.credentials.csrf_token)==issued.file_ref
        assert store.get(issued.file_ref)==issued.credentials
        details['owner_session_still_valid']=True
        details['fixture']='real storage Database, FileSecretStore, SessionService and AdminSocket'
        details['long_absolute_socket_address_exercised']=True
        return details
    finally:
        if transport:transport.close()
        database.close()


PROBES={'privacy':privacy,'empty':empty,'lifecycle':lifecycle,'missing':missing,
    'replaced':replaced,'second_identity':second_identity}

def run(case_ids):
    results=[]
    for identifier in case_ids:
        name=NATIVE_CASES[identifier]
        try:
            if name=='second_identity':selected_identity()
            unavailable=available()
            if unavailable:
                results.append({'case_id':identifier,'status':'PENDING_ENV','details':unavailable});continue
            if name not in ('privacy','second_identity') and sys.platform not in ('darwin','linux'):
                results.append({'case_id':identifier,'status':'PENDING_ENV','details':{'reason':'native Darwin or Linux ACL environment required'}});continue
            with lease() as runtime:
                cap=capability(runtime);start=bounded(runtime);owned=runtime.path
                details=PROBES[name](runtime);finish=runtime.check()
                details['shared_used_bytes']=finish['used_bytes']
                details['shared_maximum_bytes']=finish['maximum_bytes']
                details['capability_ref']='R4/runtime-capabilities/'+cap.name
            assert not owned.exists()
            details['own_lease_cleaned']=True
            results.append({'case_id':identifier,'status':'PASS','details':details})
        except SecondIdentityUnavailable as error:
            results.append({'case_id':identifier,'status':'PENDING_ENV','details':{
                'second_user_read':'NOT_EXECUTED','reason':error.code}})
        except IsolationError as error:
            results.append({'case_id':identifier,'status':'PENDING_ENV','details':{'reason':error.code}})
        except Exception as error:
            # Private paths/credentials and assertion values never enter receipts.
            results.append({'case_id':identifier,'status':'FAIL','details':{'reason':'native_probe_failed','exception_type':type(error).__name__}})
    return results
