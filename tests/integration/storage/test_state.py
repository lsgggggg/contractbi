from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import json
import os
import sqlite3
import subprocess
import sys
import time
import pytest
from pydantic import TypeAdapter
from sqlalchemy import select, update, insert, func
from openbi.domain.contracts import (WorkspaceCreateInput, SessionCreateInput, SyntheticSessionInput,
    JobSnapshot, TaskEvent, TerminalCommit, RunBinding, CatalogRelease, CatalogDraft, ConfirmationRecord,
    DocumentVersion, QueryRecipe, DashboardDocument, GovernedPlan, ResultEnvelope, FactSet, ExecutionRecord,
    OutputRefs, RequestSubmission)
from openbi.domain.hashing import content_hash, bytes_hash
from openbi.domain.state_machine import validate_transition
from openbi.storage import Database,Artifacts,Jobs,Recipes
from openbi.storage import models as m
from openbi.storage.errors import StateError
from openbi.storage.repositories import envelope,now,new_id,auxiliary
from openbi.workspace import BindingService,VersionService
from openbi.workspace.admin import CatalogTransactions
from openbi.policy import Authorizer
from openbi.policy.identity import PermissionGate,InstallationIdentity,PeerIdentity
from openbi.policy.session import FileSecretStore
from openbi.api.state.admin_ipc import AdminDispatcher,AdminSocket
from storage.counts import counts,execution_count
from storage.faults import CommitFault
from storage.barriers import AuthorizationBarrier


def test_migration_twelve_tables_and_delete_full(state,record_property):
    receipt=state.db.receipt();record_property('sqlite_environment',receipt)
    assert receipt['schema_version']==1 and receipt['journal_mode']=='delete' and receipt['synchronous']==2 and receipt['foreign_keys']==1
    assert receipt['compile_options'] and receipt['sqlite_version']
    with state.db.transaction(write=False) as c:
        actual=set(c.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").scalars())
    assert actual==set(m.metadata.tables) and len(actual)==12

def test_second_initialization_preserves_database_hash(state,record_property):
    state.create();path=state.db.path
    before=bytes_hash(path.read_bytes())
    second=Database(state.db.data_dir,allowed_root=state.db.guard.root)
    after=bytes_hash(path.read_bytes())
    record_property('migration_before_hash',before);record_property('migration_after_hash',after)
    assert after==before and second.lock is state.db.lock
    second.close()

def test_saved_content_survives_restart(state,record_property):
    state.create();ctx=state.ctx();before=state.bindings.read_view('dash1',ctx).value
    state.db.close();db=Database(state.db.data_dir,allowed_root=state.db.guard.root)
    after=BindingService(db,Authorizer(db)).read_view('dash1',ctx).value
    record_property('restart_before_content_hash',before.version.content_hash);record_property('restart_after_content_hash',after.version.content_hash)
    assert after==before and after.version.content_hash==before.version.content_hash
    db.close()

def test_before_commit_fault_rolls_back_all_metadata(state,record_property):
    args=state.stage();before=counts(state.db);fault=CommitFault('before_commit');state.db.fault=fault
    result=state.versions.commit_version(None,*args);state.db.fault=None
    record_property('before_counts',before);record_property('after_counts',counts(state.db));record_property('fault','before_commit')
    assert result.error.code=='storage_unavailable' and fault.triggered==1 and counts(state.db)==before
    with state.db.transaction(write=False) as c:
        assert Jobs(state.db,c).get('w_demo','job1').state=='running'
        assert not Artifacts(state.db,c).row('w_demo','document_version','ver1')
        assert state.db.store.orphans(Artifacts(state.db,c).references())

def test_after_commit_fault_retry_no_second_version(state,record_property):
    args=state.stage();state.db.fault=CommitFault('after_commit')
    result=state.versions.commit_version(None,*args);state.db.fault=None
    assert result.error.code=='storage_unavailable';before=counts(state.db)
    retry=state.versions.commit_version(None,*args)
    record_property('committed_counts',before);record_property('retry_counts',counts(state.db));record_property('fault','after_commit')
    assert retry.kind=='ok' and counts(state.db)==before
    assert before['document_versions']==1 and state.bindings.read_view('dash1',state.ctx()).value.binding_revision==1

def test_interrupted_recovery_is_atomic_and_idempotent(state):
    state.stage()
    with state.db.transaction() as c: assert Jobs(state.db,c).recover_interrupted()==1
    with state.db.transaction() as c:
        assert Jobs(state.db,c).recover_interrupted()==0
        job=Jobs(state.db,c).get('w_demo','job1');events=Jobs(state.db,c).events('w_demo','job1')
    assert job.state=='interrupted' and job.outputs.version_id is None and events[-1].seq==job.last_seq==2

def empty_job(state,name):
    raw=deepcopy(state.graph['job1']);raw.update(object_id=name,state='created',last_seq=0,outcome=None,
       outputs=OutputRefs(plan_id=None,result_ids=[],fact_set_id=None,document_id=None,version_id=None,run_binding_id=None).model_dump(mode='json'))
    return JobSnapshot.model_validate(raw)

def test_idempotency_same_body_is_one_job(state):
    job=empty_job(state,'job_test')
    with state.db.transaction() as c:
        repo=Jobs(state.db,c);first=repo.claim('w_demo','owner1','refresh','ver1','key1','hash1',job,state.acl,version_id='ver1')
        second=repo.claim('w_demo','owner1','refresh','ver1','key1','hash1',empty_job(state,'job_other'),state.acl,version_id='ver1')
    assert first[1] is False and second[1] is True and first[0]==second[0]

def test_idempotency_different_body_conflicts(state):
    with state.db.transaction() as c: Jobs(state.db,c).claim('w_demo','owner1','refresh','ver1','key1','hash1',empty_job(state,'job_test'),state.acl)
    with pytest.raises(StateError,match='idempotency_conflict'):
        with state.db.transaction() as c: Jobs(state.db,c).claim('w_demo','owner1','refresh','ver1','key1','hash2',empty_job(state,'job_other'),state.acl)

def test_idempotency_scope_separates_actor_operation_target(state):
    with state.db.transaction() as c:
        repo=Jobs(state.db,c)
        for index,(actor,op,target) in enumerate([('owner1','request','a'),('reader_a','request','a'),('owner1','refresh','a'),('owner1','request','b')]):
            assert repo.claim('w_demo',actor,op,target,'key','hash',empty_job(state,'job_scope'+str(index)),state.acl)[1] is False
    assert counts(state.db)['jobs']==4

def test_concurrent_base_create_has_single_winner(state):
    state.stage()
    one=state.stage('_a',version='ver_a');two=state.stage('_b',version='ver_b')
    # Each fixture references the stable initial anchor; persist it independently of these new runs.
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda args:state.versions.commit_version(None,*args),[one,two]))
    assert sum(r.kind=='ok' for r in results)==1
    assert sorted(r.error.code for r in results if r.kind=='error')==['version_conflict']
    assert counts(state.db)['document_versions']==1

def test_revoke_read_clears_all_data_keeps_revision(state):
    state.create();old=state.ctx()
    with state.db.transaction(write=False) as c: policy=state.auth.policy(c,'w_demo')
    assert state.policy([g for g in policy.grants if g.actions==['admin'] or g.actor_id!='owner1']).kind=='ok'
    ctx=state.ctx(action='read');view=state.bindings.read_view('dash1',ctx)
    assert view.kind=='ok' and view.value.binding is None and view.value.results==[] and view.value.facts==[] and view.value.evidence==[]
    assert view.value.binding_revision==1 and view.value.refresh.state in {'stale','denied'}
    assert state.bindings.read_view('dash1',old).kind=='error'

def test_reader_has_shell_without_owner_result_fallback(state):
    state.create();view=state.bindings.read_view('dash1',state.ctx('reader_a','read')).value
    assert view.binding is None and view.binding_revision==0 and view.results==[] and view.facts==[] and view.evidence==[]

def test_cross_workspace_guess_is_not_found(state):
    state.create();ctx=state.ctx().model_copy(update={'workspace_id':'w_other'})
    result=state.bindings.read_view('dash1',ctx)
    assert result.error.code=='access_denied' and '72' not in result.model_dump_json()

def test_sql_injection_label_is_literal(state):
    text="test'); DROP TABLE workspaces;--"
    result=state.workspace.create_workspace(WorkspaceCreateInput(workspace_id='w_text',label=text,kind='private'),'owner1')
    assert result.kind=='ok'
    with state.db.transaction(write=False) as c:
        assert c.execute(select(m.workspaces.c.label).where(m.workspaces.c.workspace_id=='w_text')).scalar_one()==text
        assert c.execute(select(func.count()).select_from(m.workspaces)).scalar_one()==2

def test_corruption_does_not_recreate_empty_state(tmp_path):
    root=tmp_path/'data';root.mkdir();db=Database(root,allowed_root=tmp_path);db.close()
    path=root/'state.sqlite3';path.write_bytes(b'corrupt state bytes');before=path.read_bytes()
    with pytest.raises(Exception): Database(root,allowed_root=tmp_path)
    assert path.read_bytes()==before

def test_unknown_schema_does_not_downgrade(state):
    with state.db.transaction() as c:c.exec_driver_sql('PRAGMA user_version=99')
    before=state.db.path.read_bytes()
    with pytest.raises(ValueError,match='unsupported_schema_version'):Database(state.db.data_dir,allowed_root=state.db.guard.root)
    assert state.db.path.read_bytes()==before

def test_artifact_payload_and_acl_immutable(state):
    state.create()
    with pytest.raises(StateError,match='version_conflict'):
        with state.db.transaction() as c:
            a=Artifacts(state.db,c);v=a.get('w_demo','document_version','ver1',DocumentVersion)
            a.put(v,state.acl.model_copy(update={'readers':[]}))

def test_file_tamper_fails_closed(state):
    state.create()
    with state.db.transaction(write=False) as c: row=Artifacts(state.db,c).row('w_demo','document_version','ver1')
    path=state.db.store.directory/row['storage_ref'];path.write_bytes(b'{}')
    assert state.bindings.read_view('dash1',state.ctx()).error.code=='storage_unavailable'

def test_mount_change_before_commit_rolls_back(state,monkeypatch):
    args=state.stage();before=counts(state.db);original=state.db.check;calls=0
    def changed():
        nonlocal calls
        calls+=1
        if calls==2:raise StateError('unsafe_data_dir')
        original()
    monkeypatch.setattr(state.db,'check',changed)
    assert state.versions.commit_version(None,*args).error.code=='unsafe_data_dir'
    monkeypatch.setattr(state.db,'check',original)
    assert counts(state.db)==before

def test_symlink_data_dir_rejected(tmp_path):
    (tmp_path/'real').mkdir();(tmp_path/'alias').symlink_to(tmp_path/'real',target_is_directory=True)
    with pytest.raises(StateError,match='unsafe_data_dir'):Database(tmp_path/'alias',allowed_root=tmp_path)

def test_target_permissions_fail_closed_without_real_secrets(state):
    gate=PermissionGate();report=gate.inspect(state.db.data_dir)
    if report['ignores_ownership']:
        assert report['effective_isolation'] is False
        with pytest.raises(StateError,match='unsafe_data_dir'): FileSecretStore(state.db)
        assert not (state.db.data_dir/'secrets').exists()
        dispatcher=AdminDispatcher(InstallationIdentity('owner1','synthetic_nonce'),state.workspace,state.sessions,state.policies,state.auth)
        with pytest.raises(StateError,match='unsafe_data_dir'):AdminSocket(state.db,dispatcher)
        assert not (state.db.data_dir/'admin.sock').exists()
    else: assert report['effective_isolation']

def test_synthetic_identity_cannot_enter_private_workspace(state):
    assert state.workspace.create_workspace(WorkspaceCreateInput(workspace_id='w_private',label='private',kind='private'),'owner1').kind=='ok'
    result=state.sessions.create_session(SessionCreateInput(workspace_id='w_private',identity_mode='synthetic',actor_id='reader_a'),'owner1')
    assert result.error.code=='access_denied'

def test_session_expiry_revocation_csrf(state):
    cred=state.secrets.get(state.owner_sid)
    assert state.sessions.authenticate(cred.cookie_token,csrf=cred.csrf_token)==state.owner_sid
    with pytest.raises(StateError,match='access_denied'):state.sessions.authenticate(cred.cookie_token,csrf='wrong')
    state.sessions.revoke(state.owner_sid)
    with pytest.raises(StateError,match='access_denied'):state.sessions.authenticate(cred.cookie_token)

def test_admin_dispatch_fixed_operation_and_peer(state):
    identity=InstallationIdentity('owner1','synthetic_nonce');dispatcher=AdminDispatcher(identity,state.workspace,state.sessions,state.policies,state.auth)
    peer=PeerIdentity(identity.uid,'owner1','synthetic_nonce')
    reply=dispatcher.dispatch('workspace.create',{'workspace_id':'w_admin','label':'admin','kind':'private'},peer)
    assert reply['ok'] and reply['data']['owner_actor_id']=='owner1'
    assert dispatcher.dispatch('storage.drop',{},peer)['error']['code']=='invalid_contract'
    assert dispatcher.dispatch('workspace.create',{},PeerIdentity(identity.uid+1,'owner1','synthetic_nonce'))['error']['code']=='access_denied'
    assert dispatcher.dispatch('workspace.create',{},PeerIdentity(identity.uid,'owner1','wrong'))['error']['code']=='access_denied'
    # Socket transport fixture only; does not bypass production directory permission checks.
    import socket
    class OnePeer:
        def __init__(self,peer):self.peer=peer
        def accept(self):return self.peer,None
    for frame,code in [(b'\n','invalid_contract'),(b'x'*(64*1024+1)+b'\n','resource_limit')]:
        a,b=socket.socketpair()
        try:
            transport=object.__new__(AdminSocket);transport.dispatcher=dispatcher;transport.socket=OnePeer(a)
            b.settimeout(5)
            with ThreadPoolExecutor(max_workers=1) as pool:
                sending=pool.submit(b.sendall,frame);transport.handle_once();sending.result(timeout=5)
            reply=json.loads(b.recv(4096));assert reply['ok'] is False and reply['error']['code']==code
        finally:a.close();b.close()


def catalog_args(state):
    raw=deepcopy(state.graph['cat1']);raw.update(object_id='cat2',release_no=2);raw['content_hash']=content_hash('catalog_release',raw)
    return CatalogRelease.model_validate(raw),CatalogDraft.model_validate(state.graph['draft1']['payload']),ConfirmationRecord.model_validate(state.graph['confirm1']['payload'])

def test_catalog_publish_null_base_cannot_replace_active(state):
    args=catalog_args(state);result=CatalogTransactions(state.db,state.auth).publish_catalog(*args,state.ctx(action='admin'),None)
    assert result.error.code=='version_conflict'
    with state.db.transaction(write=False) as c: assert not Artifacts(state.db,c).row('w_demo','catalog_release','cat2')

def test_catalog_publish_same_transaction_cas(state):
    args=catalog_args(state);service=CatalogTransactions(state.db,state.auth);ctx=state.ctx(action='admin')
    assert service.publish_catalog(*args,ctx,'cat1').kind=='ok'
    assert service.publish_catalog(*args,ctx,'cat1').error.code=='version_conflict'
    with state.db.transaction(write=False) as c: assert c.execute(select(m.workspaces.c.active_catalog_id).where(m.workspaces.c.workspace_id=='w_demo')).scalar_one()=='cat2'

def test_refresh_updates_binding_not_document_or_recipe(state):
    state.create();before=counts(state.db);args=state.stage('_refresh',mode='same_snapshot',revision=2,base_revision=1)
    ctx=state.ctx();assert state.bindings.publish_run(args[-1],1,ctx,args[-2]).kind=='ok'
    after=counts(state.db);view=state.bindings.read_view('dash1',state.ctx()).value
    assert after['document_versions']==before['document_versions']==1 and after['query_recipes']==before['query_recipes']==1
    assert view.binding_revision==2 and view.binding.entries[0].query_id=='query1_refresh'
    assert view.version.document_snapshot.query_ids==['query1']
    with state.db.transaction(write=False) as c:assert Recipes(state.db,c).get('w_demo','recipe1').initial_plan_id=='plan1'

def test_refresh_cas_loser_cannot_overwrite(state):
    state.create();one=state.stage('_r1',mode='same_snapshot',revision=2,base_revision=1);two=state.stage('_r2',mode='same_snapshot',revision=2,base_revision=1)
    assert state.bindings.publish_run(one[-1],1,state.ctx(),one[-2]).kind=='ok'
    result=state.bindings.publish_run(two[-1],1,state.ctx(),two[-2]);assert result.error.code=='run_binding_conflict'
    view=state.bindings.read_view('dash1',state.ctx()).value
    assert view.binding.binding_id==one[-1].binding_id
    with state.db.transaction(write=False) as c:assert Jobs(state.db,c).get('w_demo',two[-1].job_id).state=='running'

def test_revocation_before_publish_rejects_new_binding(state):
    state.create();args=state.stage('_revoke',mode='same_snapshot',revision=2,base_revision=1);ctx=state.ctx()
    with state.db.transaction(write=False) as c:p=state.auth.policy(c,'w_demo')
    assert state.policy([g for g in p.grants if g.actions==['admin'] or g.actor_id!='owner1']).kind=='ok'
    result=state.bindings.publish_run(args[-1],1,ctx,args[-2]);assert result.error.code=='stale_authorization'
    with state.db.transaction(write=False) as c:assert not Artifacts(state.db,c).row('w_demo','run_binding',args[-1].binding_id)

def test_latest_refresh_job_has_server_acceptance_order(state):
    state.create();one=state.stage('_older',mode='same_snapshot',revision=2,base_revision=1);two=state.stage('_latest',mode='same_snapshot',revision=2,base_revision=1)
    assert state.bindings.publish_run(one[-1],1,state.ctx(),one[-2]).kind=='ok'
    view=state.bindings.read_view('dash1',state.ctx()).value
    assert view.refresh.job_id==two[-1].job_id and view.refresh.state=='running' and view.binding_revision==2

def test_state_machine_rejects_terminal_retransition(state):
    state.create()
    with pytest.raises(ValueError):validate_transition('completed','running')
    with state.db.transaction(write=False) as c:assert [e.seq for e in Jobs(state.db,c).events('w_demo','job1',1)]==[2]

def test_authorization_barrier_serializes_revoke_and_response(state):
    state.create();barrier=AuthorizationBarrier();completed=Event()
    def read():
        with state.db.lock:
            view=state.bindings.read_view('dash1',state.ctx()).value
            barrier.hold()
            return view.model_dump_json()
    def revoke():
        with state.db.transaction(write=False) as c:p=state.auth.policy(c,'w_demo')
        result=state.policy([g for g in p.grants if g.actions==['admin'] or g.actor_id!='owner1']);completed.set();return result
    with ThreadPoolExecutor(max_workers=2) as pool:
        reading=pool.submit(read);barrier.wait();revoking=pool.submit(revoke)
        assert not completed.wait(.05);barrier.release.set()
        assert reading.result() and revoking.result().kind=='ok'
    assert state.bindings.read_view('dash1',state.ctx(action='read')).value.results==[]

def test_sqlite_cross_process_lock_on_target_volume(state,record_property):
    # Actual independent process; small lock probe, no production server or model.
    code='import sqlite3,sys;c=sqlite3.connect(sys.argv[1],timeout=.1);c.execute("BEGIN IMMEDIATE")'
    # Allow the interpreter to start on a busy host. SQLite's busy timeout is 100 ms.
    subprocess_timeout = 30
    with state.db.transaction() as c:
        result=subprocess.run([sys.executable,'-c',code,str(state.db.path)],capture_output=True,text=True,timeout=subprocess_timeout)
        record_property('while_locked_exit',result.returncode)
        assert result.returncode!=0 and 'locked' in result.stderr
    result=subprocess.run([sys.executable,'-c',code,str(state.db.path)],capture_output=True,text=True,timeout=subprocess_timeout)
    record_property('after_unlock_exit',result.returncode)
    assert result.returncode==0


def copy_args(state,suffix,base='ver1',version='ver2',*,switch_table=False):
    view=state.bindings.read_view('dash1',state.ctx(),base).value
    document=view.version.document_snapshot.model_copy(update={'title':'Copied presentation'},deep=True)
    if switch_table:document=document.model_copy(update={'widgets':[w.model_copy(update={'type':'table','bindings':[b.model_copy(update={'role':'detail'}) for b in w.bindings]}) for w in document.widgets]})
    request=deepcopy(state.graph['req1']);request['object_id']='req'+suffix
    binding=view.binding.model_copy(update={'binding_id':'binding'+suffix,'version_id':version,
        'run_id':'run'+suffix,'job_id':'job'+suffix,'mode':'presentation_copy','revision':1,'base_binding_revision':0})
    with state.db.transaction() as c:
        a=Artifacts(state.db,c);a.put(TypeAdapter(RequestSubmission).validate_python(request),state.acl)
        jobs=Jobs(state.db,c);raw=empty_job(state,'job'+suffix).model_copy(update={'request_id':request['object_id']})
        jobs.create(raw,'owner1',state.acl,operation='edit',target_id='dash1')
        running=raw.model_copy(update={'state':'running','last_seq':1})
        jobs.advance(running,TaskEvent(**envelope('task_event',new_id('event'),'w_demo'),job_id=raw.object_id,
           request_id=raw.request_id,seq=1,stage='executing',kind='state_changed',state='running',artifact_ref=None,error=None,occurred_at=now()))
        previous=Jobs(state.db,c).get('w_demo',view.binding.job_id)
        terminal=previous.model_copy(update={'object_id':raw.object_id,'request_id':raw.request_id,'last_seq':2,
             'outputs':previous.outputs.model_copy(update={'version_id':version,'run_binding_id':binding.binding_id})})
        recipes=[Recipes(state.db,c).get('w_demo',e.recipe_id) for e in binding.entries]
    event=TaskEvent(**envelope('task_event',new_id('event'),'w_demo'),job_id=terminal.object_id,request_id=terminal.request_id,
            seq=2,stage='terminal',kind='state_changed',state='completed',artifact_ref=version,error=None,occurred_at=now())
    return document,recipes,state.acl,TerminalCommit(job_id=terminal.object_id,expected_job_state='running',terminal=terminal,event=event),binding

def test_presentation_copy_creates_version_without_execution(state):
    state.create();before=execution_count(state.db);args=copy_args(state,'_style')
    result=state.versions.commit_version('ver1',*args);assert result.kind=='ok',result
    assert execution_count(state.db)==before==1
    old=state.bindings.read_view('dash1',state.ctx(),'ver1').value
    new=state.bindings.read_view('dash1',state.ctx()).value
    assert new.version.object_id=='ver2' and new.version.parent_version_id=='ver1'
    assert old.version.document_snapshot.title=='用电总量' and new.version.document_snapshot.title=='Copied presentation'
    assert new.binding.entries==old.binding.entries and counts(state.db)['query_recipes']==1
    before_counts=counts(state.db);assert state.versions.commit_version('ver1',*args).kind=='ok' and counts(state.db)==before_counts

def test_switch_table_preserves_execution_and_history(state):
    state.create();args=copy_args(state,'_table',switch_table=True)
    result=state.versions.commit_version('ver1',*args);assert result.kind=='ok',result
    assert execution_count(state.db)==1
    assert state.bindings.read_view('dash1',state.ctx()).value.version.change_kind=='switch_table'
    assert state.bindings.read_view('dash1',state.ctx(),'ver1').value.version.document_snapshot.widgets[0].type=='number'

def test_history_cannot_become_edit_base(state):
    state.create();first=copy_args(state,'_first');assert state.versions.commit_version('ver1',*first).kind=='ok'
    second=copy_args(state,'_stale',version='ver3')
    assert state.versions.commit_version('ver1',*second).error.code=='version_conflict'
    assert counts(state.db)['document_versions']==2

def test_cursor_pages_and_wrong_scope_rejected(state):
    state.create();args=copy_args(state,'_page');assert state.versions.commit_version('ver1',*args).kind=='ok'
    first=state.versions.list_versions('dash1',state.ctx(),limit=1).value
    assert first.items[0].version_id=='ver1' and first.next_cursor
    second=state.versions.list_versions('dash1',state.ctx(),limit=1,cursor=first.next_cursor).value
    assert second.items[0].version_id=='ver2' and second.next_cursor is None
    assert state.versions.list_versions('other',state.ctx(),cursor=first.next_cursor).error.code=='invalid_contract'
    assert state.versions.list_versions('dash1',state.ctx(),cursor='%%%').error.code=='invalid_contract'

def test_number_commit_has_no_version_and_is_idempotent(state):
    args=state.stage(output_mode='number');terminal=args[-2]
    outputs=terminal.terminal.outputs.model_copy(update={'document_id':None,'version_id':None,'run_binding_id':None})
    job=terminal.terminal.model_copy(update={'output_mode':'number','outputs':outputs})
    terminal=terminal.model_copy(update={'terminal':job,'event':terminal.event.model_copy(update={'artifact_ref':'facts1'})})
    with state.db.transaction(write=False) as c:
        a=Artifacts(state.db,c);plan=a.get('w_demo','governed_plan','plan1',GovernedPlan)
        result=a.get('w_demo','result_envelope','result1',ResultEnvelope);fact=a.get('w_demo','fact_set','facts1',FactSet)
    answer=state.versions.commit_answer(plan,[result],[fact],state.acl,terminal)
    assert answer.kind=='ok',answer
    assert answer.value.version_id is None and answer.value.run_binding_id is None
    before=counts(state.db);assert state.versions.commit_answer(plan,[result],[fact],state.acl,terminal).kind=='ok'
    assert counts(state.db)==before and before['document_versions']==0

def test_reference_resolver_rejects_dangling_evidence_hash(state):
    args=state.stage()
    with state.db.transaction() as c:c.execute(update(m.artifacts).where(m.artifacts.c.artifact_id=='ev1').values(available=0))
    result=state.versions.commit_version(None,*args)
    assert result.error.code=='invalid_bindings' and counts(state.db)['document_versions']==0

def test_reader_binding_uses_own_results_and_auth_scope(state):
    state.create();args=state.stage('_reader',actor='reader_a',mode='same_snapshot',revision=1,base_revision=0)
    assert state.bindings.publish_run(args[-1],0,state.ctx('reader_a'),args[-2]).kind=='ok'
    owner=state.bindings.read_view('dash1',state.ctx()).value
    reader=state.bindings.read_view('dash1',state.ctx('reader_a','read')).value
    assert owner.binding.actor_id=='owner1' and reader.binding.actor_id=='reader_a'
    assert owner.results[0].object_id=='result1' and reader.results[0].object_id=='result1_reader'
    assert owner.results[0].rows==[['72.00']] and reader.results[0].rows==[['24.00']]

def test_job_event_duplicate_cannot_create_sequence_gap(state):
    state.stage()
    with pytest.raises(StateError,match='version_conflict'):
        with state.db.transaction() as c:
            job=Jobs(state.db,c).get('w_demo','job1')
            event=TaskEvent(**envelope('task_event',new_id('event'),'w_demo'),job_id='job1',request_id='req1',seq=3,
              stage='executing',kind='state_changed',state='running',artifact_ref=None,error=None,occurred_at=now())
            Jobs(state.db,c).advance(job.model_copy(update={'last_seq':3}),event)
    with state.db.transaction(write=False) as c:assert Jobs(state.db,c).get('w_demo','job1').last_seq==1

def test_process_crash_rolls_back_incomplete_sqlite_transaction(state):
    before=state.db.path.read_bytes()
    code='import sqlite3,sys,os;c=sqlite3.connect(sys.argv[1]);c.execute("BEGIN IMMEDIATE");c.execute("UPDATE workspaces SET label=? WHERE workspace_id=?",("uncommitted","w_demo"));os._exit(17)'
    result=subprocess.run([sys.executable,'-c',code,str(state.db.path)],capture_output=True,timeout=5)
    assert result.returncode==17
    with state.db.transaction(write=False) as c:
        assert c.execute(select(m.workspaces.c.label).where(m.workspaces.c.workspace_id=='w_demo')).scalar_one()=='synthetic test'
    assert state.db.path.read_bytes()==before


def test_status_database_missing_is_not_silently_created(state):
    path=state.db.path;retained=path.with_name('state-retained.sqlite3');path.rename(retained)
    with pytest.raises(StateError,match='storage_unavailable'):
        with state.db.transaction():pass
    assert not path.exists() and retained.is_file()
    retained.rename(path)

def test_status_database_replaced_is_rejected(state):
    path=state.db.path;retained=path.with_name('state-retained.sqlite3');path.rename(retained);path.write_bytes(retained.read_bytes())
    with pytest.raises(StateError,match='unsafe_data_dir'):
        with state.db.transaction():pass

def test_native_socket_peer_identity(state):
    import socket
    identity=InstallationIdentity('owner1','synthetic_nonce')
    a,b=socket.socketpair()
    try:
        peer=identity.from_socket(a,'synthetic_nonce')
        assert peer.uid==os.geteuid() and identity.verify(peer)=='owner1'
        with pytest.raises(StateError,match='access_denied'):identity.from_socket(a,'wrong')
    finally:a.close();b.close()

def test_unauthorized_public_artifact_reads_have_no_rows(state):
    from openbi.storage.reads import AuthorizedReads
    state.create();reads=AuthorizedReads(state.db,state.auth)
    for kind,identifier in [('result_envelope','result1'),('fact_set','facts1'),('query_evidence','evidence1')]:
        result=reads.read(kind,identifier,state.ctx('reader_a','read'))
        assert result.kind=='error' and '72.00' not in result.model_dump_json()
    result=reads.read('result_envelope','result1',state.ctx())
    assert result.kind=='ok' and result.value.rows==[['72.00']]

def test_read_only_grant_cannot_refresh(state):
    state.create()
    with state.db.transaction(write=False) as c:p=state.auth.policy(c,'w_demo')
    grants=[g.model_copy(update={'actions':['read']}) if g.actor_id=='reader_a' else g for g in p.grants]
    assert state.policy(grants).kind=='ok'
    assert state.auth.resolve_access(state.reader_sid,'w_demo','query').error.code=='access_denied'
    assert state.bindings.read_view('dash1',state.ctx('reader_a','read')).value.binding is None

def test_bad_binding_result_never_creates_completed_version(state):
    args=state.stage();binding=args[-1].model_copy(update={'entries':[args[-1].entries[0].model_copy(update={'result_id':'result_missing'})]})
    result=state.versions.commit_version(None,*args[:-1],binding)
    assert result.kind=='error' and counts(state.db)['document_versions']==0
    with state.db.transaction(write=False) as c:assert Jobs(state.db,c).get('w_demo','job1').state=='running'

def test_catalog_publish_revocation_before_commit_no_pointer_move(state):
    args=catalog_args(state);ctx=state.ctx(action='admin')
    with state.db.transaction(write=False) as c:p=state.auth.policy(c,'w_demo')
    assert state.policy([g for g in p.grants if 'admin' not in g.actions]).kind=='ok'
    result=CatalogTransactions(state.db,state.auth).publish_catalog(*args,ctx,'cat1')
    assert result.error.code=='stale_authorization'
    with state.db.transaction(write=False) as c:assert c.execute(select(m.workspaces.c.active_catalog_id).where(m.workspaces.c.workspace_id=='w_demo')).scalar_one()=='cat1'


def test_bootstrap_before_commit_fault_can_retry_once(state):
    token=state.sessions.provision_bootstrap();state.db.fault=CommitFault('before_commit')
    with pytest.raises(StateError,match='storage_unavailable'):state.sessions.exchange_bootstrap(token)
    state.db.fault=None;issued=state.sessions.exchange_bootstrap(token)
    assert state.sessions.authenticate(issued.credentials.cookie_token)==issued.file_ref
    with pytest.raises(StateError,match='access_denied'):state.sessions.exchange_bootstrap(token)

def test_bootstrap_after_commit_fault_cannot_issue_twice(state):
    token=state.sessions.provision_bootstrap();state.db.fault=CommitFault('after_commit')
    with pytest.raises(StateError,match='storage_unavailable'):state.sessions.exchange_bootstrap(token)
    state.db.fault=None
    with state.db.transaction(write=False) as c:before=c.execute(select(func.count()).select_from(m.sessions)).scalar_one()
    with pytest.raises(StateError,match='access_denied'):state.sessions.exchange_bootstrap(token)
    with state.db.transaction(write=False) as c:assert c.execute(select(func.count()).select_from(m.sessions)).scalar_one()==before
