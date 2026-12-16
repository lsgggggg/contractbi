"""Exercise publication through the same typed scope consumed by application."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
import pytest
from sqlalchemy import event, select
from openbi.domain.contracts import FactSet, GovernedPlan, ResultEnvelope, CatalogRelease
from openbi.storage import UnitOfWork, Artifacts, Jobs, StateError
from openbi.storage import models as m
from openbi.storage.reads import AuthorizedReads
from storage.counts import counts
from storage.faults import CommitFault
from storage.barriers import AuthorizationBarrier

def scope(state): return UnitOfWork(state.db,state.auth).atomic()

def assert_rolled_back(state,before,prepared,record_property):
    after=counts(state.db)
    record_property('before_counts',before);record_property('after_counts',after)
    assert after==before
    entry=prepared.args[-1].entries[0]
    with state.db.transaction(write=False) as c:
        a=Artifacts(state.db,c)
        for kind,identifier in [('governed_plan',entry.plan_id),('query_ir',entry.query_id),
            ('execution_record',entry.execution_id),('result_envelope',entry.result_id),
            ('fact_set',entry.fact_set_id),('query_evidence',entry.evidence_id),
            ('run_binding',prepared.args[-1].binding_id)]:
            assert a.row('w_demo',kind,identifier) is None
        with pytest.raises(StateError,match='access_denied'):Jobs(state.db,c).get('w_demo',prepared.created.object_id)
        orphaned=state.db.store.orphans(a.references())
        assert orphaned
        record_property('orphan_file_count',len(orphaned))
    assert AuthorizedReads(state.db,state.auth).read('result_envelope',entry.result_id,prepared.context).error.code=='access_denied'

def test_atomic_create_single_connection_and_boundary(state,record_property):
    prepared=state.prepare();connections=[];commits=[]
    event.listen(state.db.engine,'begin',lambda c:connections.append(id(c)))
    event.listen(state.db.engine,'commit',lambda c:commits.append(id(c)))
    with scope(state) as tx:
        prepared.stage(tx)
        receipt=tx.commit_version(None,*prepared.args)
    assert len(connections)==len(commits)==1 and connections==commits
    record_property('connection_count',len(connections));record_property('commit_count',len(commits))
    assert receipt.version_id=='ver1' and receipt.committed_seq==2
    view=state.bindings.read_view('dash1',prepared.context).value
    assert view.binding.binding_id=='binding1' and view.results[0].object_id=='result1'
    with state.db.transaction(write=False) as c:
        assert Jobs(state.db,c).get('w_demo','job1').state=='completed'
        assert [e.seq for e in Jobs(state.db,c).events('w_demo','job1')]==[1,2]

def test_atomic_before_commit_fault_no_metadata(state,record_property):
    prepared=state.prepare();before=counts(state.db);fault=CommitFault('before_commit');state.db.fault=fault
    try:
        with pytest.raises(StateError,match='storage_unavailable'):
            with scope(state) as tx:
                prepared.stage(tx);tx.commit_version(None,*prepared.args)
    finally:state.db.fault=None
    assert fault.triggered==1
    assert_rolled_back(state,before,prepared,record_property)

def test_atomic_failure_after_terminal_rolls_back_events(state,record_property):
    prepared=state.prepare();before=counts(state.db)
    with pytest.raises(StateError,match='storage_unavailable'):
        with scope(state) as tx:
            prepared.stage(tx);tx.commit_version(None,*prepared.args)
            raise StateError('storage_unavailable')
    assert_rolled_back(state,before,prepared,record_property)

def test_atomic_existing_job_remains_running_on_failure(state):
    prepared=state.prepare()
    with state.db.transaction() as c:
        a=Artifacts(state.db,c);a.put(prepared.artifacts[0],prepared.args[2])
        Jobs(state.db,c).create(prepared.created,'owner1',prepared.args[2])
        Jobs(state.db,c).advance(prepared.running,prepared.started)
    before=counts(state.db);state.db.fault=CommitFault('before_commit')
    try:
        with pytest.raises(StateError,match='storage_unavailable'):
            with scope(state) as tx:
                for value in prepared.artifacts[1:]:tx.stage_artifact(value,prepared.args[2])
                tx.commit_version(None,*prepared.args)
    finally:state.db.fault=None
    assert counts(state.db)==before
    with state.db.transaction(write=False) as c:
        assert Jobs(state.db,c).get('w_demo','job1')==prepared.running
        assert Jobs(state.db,c).events('w_demo','job1')==[prepared.started]

def number(prepared):
    terminal=prepared.args[-2]
    output=terminal.terminal.outputs.model_copy(update={'document_id':None,'version_id':None,'run_binding_id':None})
    terminal=terminal.model_copy(update={'terminal':terminal.terminal.model_copy(update={'outputs':output}),
        'event':terminal.event.model_copy(update={'artifact_ref':output.fact_set_id})})
    plan=next(v for v in prepared.artifacts if isinstance(v,GovernedPlan))
    results=[v for v in prepared.artifacts if isinstance(v,ResultEnvelope)]
    facts=[v for v in prepared.artifacts if isinstance(v,FactSet)]
    return plan,results,facts,prepared.args[2],terminal

def test_atomic_number_uses_same_boundary(state):
    prepared=state.prepare(output_mode='number')
    with scope(state) as tx:
        prepared.stage(tx,recipe=False);receipt=tx.commit_answer(*number(prepared))
    assert receipt.version_id is receipt.run_binding_id is None
    after=counts(state.db)
    assert after['document_versions']==after['query_recipes']==0 and after['job_events']==2

def test_atomic_number_failure_retains_only_orphan_files(state,record_property):
    prepared=state.prepare(output_mode='number');before=counts(state.db)
    state.db.fault=CommitFault('before_commit')
    try:
        with pytest.raises(StateError,match='storage_unavailable'):
            with scope(state) as tx:
                prepared.stage(tx,recipe=False);tx.commit_answer(*number(prepared))
    finally:state.db.fault=None
    assert_rolled_back(state,before,prepared,record_property)

def test_atomic_refresh_preserves_document_and_recipe(state):
    state.create();old=state.bindings.read_view('dash1',state.context).value
    prepared=state.prepare('_atomic',mode='same_snapshot',revision=2,base_revision=1)
    with scope(state) as tx:
        prepared.stage(tx,recipe=False)
        receipt=tx.publish_run(prepared.args[-1],1,prepared.context,prepared.args[-2])
    view=state.bindings.read_view('dash1',prepared.context).value
    assert receipt.version_id=='ver1' and view.version==old.version
    assert view.binding_revision==2 and view.results[0].object_id=='result1_atomic'
    assert counts(state.db)['query_recipes']==1

def test_atomic_refresh_failure_preserves_previous_binding(state,record_property):
    state.create();prepared=state.prepare('_atomic_fail',mode='same_snapshot',revision=2,base_revision=1)
    before=counts(state.db);old=state.bindings.read_view('dash1',prepared.context).value
    state.db.fault=CommitFault('before_commit')
    try:
        with pytest.raises(StateError,match='storage_unavailable'):
            with scope(state) as tx:
                prepared.stage(tx,recipe=False);tx.publish_run(prepared.args[-1],1,prepared.context,prepared.args[-2])
    finally:state.db.fault=None
    assert_rolled_back(state,before,prepared,record_property)
    assert state.bindings.read_view('dash1',prepared.context).value==old

def test_atomic_cas_loser_has_no_new_results_or_job(state,record_property):
    state.create()
    one=state.prepare('_win',mode='same_snapshot',revision=2,base_revision=1)
    two=state.prepare('_lose',mode='same_snapshot',revision=2,base_revision=1)
    with scope(state) as tx:
        one.stage(tx,recipe=False);tx.publish_run(one.args[-1],1,one.context,one.args[-2])
    before=counts(state.db)
    with pytest.raises(StateError,match='run_binding_conflict'):
        with scope(state) as tx:
            two.stage(tx,recipe=False);tx.publish_run(two.args[-1],1,two.context,two.args[-2])
    assert_rolled_back(state,before,two,record_property)
    assert state.bindings.read_view('dash1',one.context).value.binding.binding_id==one.args[-1].binding_id

def revoke(state):
    with state.db.transaction(write=False) as c:policy=state.auth.policy(c,'w_demo')
    assert state.policy([g for g in policy.grants if g.actions==['admin'] or g.actor_id!='owner1']).kind=='ok'

def test_atomic_current_permission_denial_rolls_back_staging(state,record_property):
    prepared=state.prepare();revoke(state);before=counts(state.db)
    with pytest.raises(StateError,match='stale_authorization'):
        with scope(state) as tx:
            prepared.stage(tx);tx.commit_version(None,*prepared.args)
    assert_rolled_back(state,before,prepared,record_property)

def test_atomic_authorization_recheck_holds_same_lock_and_connection(state,monkeypatch,record_property):
    prepared=state.prepare();barrier=AuthorizationBarrier();attempt=Event();finished=Event();seen=[]
    current=state.auth.current
    def held(c,context,action=None):
        seen.append(id(c))
        if len(seen)==1:barrier.hold()
        return current(c,context,action)
    monkeypatch.setattr(state.auth,'current',held)
    def commit():
        with scope(state) as tx:
            prepared.stage(tx);return tx.commit_version(None,*prepared.args)
    def change():
        attempt.set();revoke(state);finished.set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        committing=pool.submit(commit);barrier.wait();revoking=pool.submit(change)
        assert attempt.wait(5) and not finished.wait(.05)
        barrier.release.set();receipt=committing.result(timeout=10);revoking.result(timeout=10)
    record_property('publication_connection_ids',seen[:3])
    assert len(set(seen[:3]))==1 and receipt.version_id=='ver1' and finished.is_set()
    monkeypatch.setattr(state.auth,'current',current)
    assert state.bindings.read_view('dash1',state.ctx(action='read')).value.results==[]

def test_atomic_caught_error_cannot_commit_staged_artifacts(state,record_property):
    prepared=state.prepare();before=counts(state.db)
    with pytest.raises(StateError,match='not_ready'):
        with scope(state) as tx:
            prepared.stage(tx)
            bad=replace(prepared,args=(*prepared.args[:-1],prepared.args[-1].model_copy(update={'revision':2})))
            with pytest.raises(StateError,match='invalid_bindings'):tx.commit_version(None,*bad.args)
    assert_rolled_back(state,before,prepared,record_property)

def test_atomic_missing_terminal_cannot_publish_staging(state,record_property):
    prepared=state.prepare();before=counts(state.db)
    with pytest.raises(StateError,match='not_ready'):
        with scope(state) as tx:prepared.stage(tx)
    assert_rolled_back(state,before,prepared,record_property)

def test_atomic_closed_handle_and_second_terminal_rejected(state):
    prepared=state.prepare()
    with scope(state) as tx:
        prepared.stage(tx);tx.commit_version(None,*prepared.args)
    with pytest.raises(StateError,match='not_ready'):tx.stage_artifact(prepared.artifacts[0],prepared.args[2])
    before=counts(state.db)
    with pytest.raises(StateError,match='not_ready'):
        with scope(state) as other:
            other.commit_version(None,*prepared.args)
            with pytest.raises(StateError,match='not_ready'):other.commit_version(None,*prepared.args)
    assert counts(state.db)==before

def test_atomic_after_commit_ambiguous_failure_exact_retry(state):
    prepared=state.prepare();state.db.fault=CommitFault('after_commit')
    try:
        with pytest.raises(StateError,match='storage_unavailable'):
            with scope(state) as tx:
                prepared.stage(tx);tx.commit_version(None,*prepared.args)
    finally:state.db.fault=None
    before=counts(state.db)
    with scope(state) as tx:receipt=tx.commit_version(None,*prepared.args)
    assert counts(state.db)==before and receipt.committed_seq==2

def test_catalog_metrics_survive_publish_and_restart(state):
    from copy import deepcopy
    from openbi.domain.hashing import content_hash
    from openbi.workspace.admin import CatalogTransactions
    from openbi.domain.contracts import CatalogDraft,ConfirmationRecord
    raw=deepcopy(state.graph['cat1']);raw.update(object_id='cat_labels',release_no=2)
    raw['metrics'][0]['label']='用电量（发布口径）';raw['content_hash']=content_hash('catalog_release',raw)
    catalog=CatalogRelease.model_validate(raw)
    result=CatalogTransactions(state.db,state.auth).publish_catalog(catalog,
        CatalogDraft.model_validate(state.graph['draft1']['payload']),
        ConfirmationRecord.model_validate(state.graph['confirm1']['payload']),state.ctx(action='admin'),'cat1')
    assert result.kind=='ok'
    from openbi.storage import Database
    second=Database(state.db.data_dir,allowed_root=state.db.guard.root)
    try:
        with second.transaction(write=False) as c:assert Artifacts(second,c).get('w_demo','catalog_release','cat_labels',CatalogRelease)==catalog
    finally:second.close()

def test_catalog_wrong_metric_contract_pair_cannot_move_pointer(state):
    from copy import deepcopy
    from openbi.domain.hashing import content_hash
    from openbi.workspace.admin import CatalogTransactions
    from openbi.domain.contracts import CatalogDraft,ConfirmationRecord
    raw=deepcopy(state.graph['cat1']);raw.update(object_id='cat_bad_metric',release_no=2)
    raw['metrics'][0]['metric_id']='m_wrong';raw['content_hash']=content_hash('catalog_release',raw)
    result=CatalogTransactions(state.db,state.auth).publish_catalog(CatalogRelease.model_validate(raw),
        CatalogDraft.model_validate(state.graph['draft1']['payload']),
        ConfirmationRecord.model_validate(state.graph['confirm1']['payload']),state.ctx(action='admin'),'cat1')
    assert result.error.code=='invalid_contract'
    with state.db.transaction(write=False) as c:
        assert Artifacts(state.db,c).row('w_demo','catalog_release','cat_bad_metric') is None
        assert c.execute(select(m.workspaces.c.active_catalog_id).where(m.workspaces.c.workspace_id=='w_demo')).scalar_one()=='cat1'
