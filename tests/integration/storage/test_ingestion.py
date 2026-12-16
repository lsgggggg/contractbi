"""Immutable import and atomic catalog publication through the actual onboarding port."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import pytest
from sqlalchemy import event,select,func
from openbi.catalog.release import CatalogService
from openbi.catalog.metrics import catalog_configuration,CONFIGURATION_SCOPE
from openbi.domain.contracts import CatalogRelease,ContentArtifact,ContentArtifactRecord,PolicyEntry
from openbi.domain.hashing import bytes_hash,content_hash,canonical_json
from openbi.connections.errors import IngestionError
from openbi.storage import Database,Artifacts,IngestionRepository,UnitOfWork
from openbi.storage.ingestion import analysis_key
from openbi.storage.repositories import auxiliary
from openbi.storage import models as m
from openbi.workspace import CatalogPublisher
from storage.ingestion import importer
from storage.counts import counts
from storage.faults import CommitFault
from storage.barriers import AuthorizationBarrier


def active(state):
    with state.db.transaction(write=False) as c:
        return c.execute(select(m.workspaces.c.active_catalog_id).where(m.workspaces.c.workspace_id=='w_demo')).scalar_one()

def release(state,identifier):
    with state.db.transaction(write=False) as c:
        return Artifacts(state.db,c).get('w_demo','catalog_release',identifier,CatalogRelease)

def approved(state,tmp_path):
    setup=importer(state,tmp_path);receipt=setup.imported();draft,approval=setup.approved(receipt)
    return setup,receipt,draft,approval

def test_import_definition_content_survives_restart(state,tmp_path,record_property):
    setup=importer(state,tmp_path);receipt=setup.imported();repo=setup.repository
    draft=repo.draft('w_demo',receipt.catalog_draft_id);contracts=repo.contracts('w_demo',draft.contract_ids)
    configuration=catalog_configuration(draft,contracts,repo,'w_demo')
    ref=next(r for r in contracts[0].evidence if r.kind=='definition')
    evidence=repo.evidence('w_demo',ref.evidence_id);raw=repo.content('w_demo',evidence.content_artifact_id)
    assert bytes_hash(raw)==ref.content_hash==evidence.content_hash
    assert ref.scope==CONFIGURATION_SCOPE and all(ref in c.evidence for c in contracts)
    assert {e.metric_id:e.label for e in configuration.metrics}=={'m_used':'用电量','m_meter_end':'期末读数','m_rows':'记录数'}
    path=repo.analysis_path('w_demo',receipt.source_snapshot_id);assert path.is_file()
    state.db.close()
    restarted=Database(state.db.data_dir,allowed_root=state.db.guard.root)
    try:
        from openbi.policy import Authorizer
        persisted=IngestionRepository(restarted,Authorizer(restarted),setup.context)
        assert persisted.content('w_demo',evidence.content_artifact_id)==raw
        assert persisted.evidence('w_demo',ref.evidence_id)==evidence
        assert persisted.contracts('w_demo',draft.contract_ids)==contracts
        pack=__import__('json').loads((setup.package/'pack.yaml').read_text())
        assert persisted.imported('w_demo',pack['pack_id'],pack['pack_version'],receipt.manifest_hash)==receipt
        assert persisted.analysis_path('w_demo',receipt.source_snapshot_id).read_bytes()==path.read_bytes()
        with restarted.transaction(write=False) as c:
            assert not restarted.store.orphans(Artifacts(restarted,c).references())
        record_property('definition_hash',ref.content_hash)
    finally:restarted.close()

def test_content_hash_mismatch_rolls_back_without_reference(state):
    context=state.ctx(action='admin');repo=IngestionRepository(state.db,state.auth,context);before=counts(state.db)
    raw=b'approved bytes';record=auxiliary(ContentArtifact(content_hash=bytes_hash(raw),media_type='text/plain'),
        'content_artifact','new_content','w_demo')
    with pytest.raises(IngestionError,match='invalid_contract'):repo.put_artifact(record,b'changed bytes')
    assert counts(state.db)==before
    with pytest.raises(IngestionError,match='access_denied'):repo.content('w_demo','new_content')

def test_import_before_commit_failure_rolls_back_and_retains_orphans(state,tmp_path,record_property):
    setup=importer(state,tmp_path);before=counts(state.db);fault=CommitFault('before_commit');state.db.fault=fault
    try:
        with pytest.raises(IngestionError,match='storage_unavailable'):setup.stage_import()
    finally:state.db.fault=None
    assert fault.triggered==1
    assert counts(state.db)==before and active(state)=='cat1'
    with state.db.transaction(write=False) as c:
        orphaned=state.db.store.orphans(Artifacts(state.db,c).references());assert orphaned
    record_property('orphan_count',len(orphaned))
    assert setup.imported().reused is False

def test_import_repeated_request_reuses_immutable_graph(state,tmp_path):
    setup=importer(state,tmp_path);receipt=setup.imported();before=counts(state.db)
    repeat=setup.imported()
    assert repeat.reused and repeat.model_copy(update={'reused':False})==receipt
    assert counts(state.db)==before

def test_content_id_cannot_be_rebound(state):
    repo=IngestionRepository(state.db,state.auth,state.ctx(action='admin'))
    first=b'original';record=auxiliary(ContentArtifact(content_hash=bytes_hash(first),media_type='text/plain'),
        'content_artifact','immutable_content','w_demo');repo.put_artifact(record,first)
    changed=b'replacement';other=auxiliary(ContentArtifact(content_hash=bytes_hash(changed),media_type='text/plain'),
        'content_artifact','immutable_content','w_demo')
    with pytest.raises(IngestionError,match='version_conflict'):repo.put_artifact(other,changed)
    assert repo.content('w_demo','immutable_content')==first
    with state.db.transaction(write=False) as c:
        assert bytes_hash(changed)[7:]+'.json' in state.db.store.orphans(Artifacts(state.db,c).references())

def test_import_stale_context_and_cross_workspace_refused(state,tmp_path):
    setup=importer(state,tmp_path);assert state.policy().kind=='ok';before=counts(state.db)
    result=setup.importer.import_data(setup.request,setup.context)
    assert result.kind=='error' and result.error.code=='stale_authorization' and counts(state.db)==before
    fresh=IngestionRepository(state.db,state.auth,state.ctx(action='admin'))
    with pytest.raises(IngestionError,match='access_denied'):fresh.resource('another_workspace','import_data')
    with pytest.raises(IngestionError,match='access_denied'):fresh.require_admin(state.ctx('reader_a'))

def test_catalog_publish_final_metric_ids_hash_and_single_boundary(state,tmp_path,record_property):
    setup,receipt,draft,approval=approved(state,tmp_path)
    original=setup.repository.contracts('w_demo',draft.contract_ids)
    begins=[];commits=[]
    begin=lambda c:begins.append(id(c));commit=lambda c:commits.append(id(c))
    event.listen(state.db.engine,'begin',begin);event.listen(state.db.engine,'commit',commit)
    try:result=UnitOfWork(state.db,state.auth).publish_catalog(draft,approval,setup.context,'cat1')
    finally:event.remove(state.db.engine,'begin',begin);event.remove(state.db.engine,'commit',commit)
    assert result.kind=='ok',result
    assert len(begins)==len(commits)==1 and begins==commits
    record_property('connection_count',len(begins));record_property('commit_count',len(commits))
    published=release(state,result.value.catalog_release_id)
    assert active(state)==published.object_id and published.release_no==2
    assert content_hash('catalog_release',published.model_dump(mode='json'))==published.content_hash
    confirmed=setup.repository.contracts('w_demo',published.contract_ids)
    assert {c.object_id for c in confirmed}.isdisjoint(draft.contract_ids)
    expected={'m_used':'用电量','m_meter_end':'期末读数','m_rows':'记录数'}
    assert {m.metric_id:m.label for m in published.metrics}==expected
    assert {m.contract_id for m in published.metrics}==set(published.contract_ids)
    for c,prior in zip(confirmed,original):
        assert c.confirmation=='confirmed' and c.revision==prior.revision+1
        assert c.evidence==prior.evidence and c.metric_id==prior.metric_id
        assert c.provenance.parents==[prior.object_id]
    assert setup.repository.contracts('w_demo',draft.contract_ids)==original
    renamed=published.model_dump(mode='json');renamed['metrics'][0]['label']='other explicit name'
    assert content_hash('catalog_release',renamed)!=published.content_hash

def test_onboarding_services_consume_real_repository_and_publisher(state,tmp_path):
    setup,receipt,draft,approval=approved(state,tmp_path)
    result=CatalogService(setup.repository,CatalogPublisher(state.db,state.auth)).publish_catalog(
        draft,approval,setup.context,'cat1')
    assert result.kind=='ok',result
    assert release(state,result.value.catalog_release_id).source_snapshot_id==receipt.source_snapshot_id

def test_catalog_commit_fault_rolls_back_confirmed_contracts_and_pointer(state,tmp_path,record_property):
    setup,_,draft,approval=approved(state,tmp_path);before=counts(state.db)
    state.db.fault=CommitFault('before_commit')
    try:result=CatalogPublisher(state.db,state.auth).publish_catalog(draft,approval,setup.context,'cat1')
    finally:state.db.fault=None
    assert result.kind=='error' and result.error.code=='storage_unavailable'
    assert counts(state.db)==before and active(state)=='cat1'
    assert all(c.confirmation=='draft' for c in setup.repository.contracts('w_demo',draft.contract_ids))
    with state.db.transaction(write=False) as c:
        orphans=state.db.store.orphans(Artifacts(state.db,c).references());assert orphans
    record_property('orphan_count',len(orphans))

def test_catalog_base_cas_and_unstored_approval_refused(state,tmp_path):
    setup,_,draft,approval=approved(state,tmp_path);before=counts(state.db)
    publisher=CatalogPublisher(state.db,state.auth)
    assert publisher.publish_catalog(draft,approval,setup.context,None).error.code=='version_conflict'
    fake=approval.model_copy(update={'approved_at':'2026-10-02T00:00:00Z'})
    assert publisher.publish_catalog(draft,fake,setup.context,'cat1').error.code=='access_denied'
    assert counts(state.db)==before and active(state)=='cat1'

def test_catalog_tampered_definition_bytes_refused(state,tmp_path):
    setup,_,draft,approval=approved(state,tmp_path)
    contracts=setup.repository.contracts('w_demo',draft.contract_ids)
    reference=next(r for r in contracts[0].evidence if r.kind=='definition')
    evidence=setup.repository.evidence('w_demo',reference.evidence_id)
    path=state.db.store.directory/(evidence.content_hash[7:]+'.json');raw=path.read_bytes();before=counts(state.db)
    try:
        path.write_bytes(b'tampered_definition_marker')
        result=CatalogPublisher(state.db,state.auth).publish_catalog(draft,approval,setup.context,'cat1')
        assert result.kind=='error' and result.error.code=='storage_unavailable'
        assert counts(state.db)==before and active(state)=='cat1'
    finally:path.write_bytes(raw)

def test_catalog_no_configuration_is_not_publishable(state,tmp_path):
    # A typed negative graph removes definition evidence, without repeating the
    # unrelated onboarding database writer. Old immutable objects are never edited.
    setup=importer(state,tmp_path);setup.imported()
    from storage.ingestion import prepared_import
    from openbi.domain.contracts import CatalogDraft
    (snapshot,draft,contracts,artifacts,receipt,_,version,contents),data=prepared_import()
    contracts=[c.model_copy(update={'object_id':'unnamed_'+c.object_id,
        'evidence':[r for r in c.evidence if r.kind!='definition']}) for c in contracts]
    raw=draft.model_dump(mode='json');raw.update(draft_id='unnamed_draft',contract_ids=[c.object_id for c in contracts])
    raw['content_hash']=content_hash('catalog_draft',raw);draft=CatalogDraft.model_validate(raw)
    definition_ids={a.record_id for a in artifacts if a.record_type=='evidence_record' and a.payload.kind=='definition'}
    definition_contents={a.payload.content_artifact_id for a in artifacts if a.record_id in definition_ids}
    artifacts=[a for a in artifacts if a.record_type!='catalog_draft' and
               a.record_id not in definition_ids|definition_contents]
    artifacts.append(auxiliary(draft,'catalog_draft',draft.draft_id,'w_demo'))
    contents=tuple((a,b) for a,b in contents if a.record_id not in definition_contents)
    receipt=receipt.model_copy(update={'catalog_draft_id':draft.draft_id})
    path=state.db.data_dir/'unnamed-import.duckdb';path.write_bytes(data)
    setup.repository.commit_import(snapshot,draft,contracts,artifacts,path,receipt,'missing-label-fixture',version,contents)
    from openbi.domain.contracts import CatalogInspectInput
    result=CatalogService(setup.repository,CatalogPublisher(state.db,state.auth)).inspect_catalog(
        CatalogInspectInput(draft_id=receipt.catalog_draft_id),setup.context)
    assert result.kind=='ok' and 'invalid_contract' in result.value.diagnostics and active(state)=='cat1'

def test_published_projection_hides_ungranted_names(state,tmp_path):
    setup,_,draft,approval=approved(state,tmp_path)
    result=CatalogPublisher(state.db,state.auth).publish_catalog(draft,approval,setup.context,'cat1')
    assert result.kind=='ok',result
    catalog=release(state,result.value.catalog_release_id)
    projected=state.auth.authorized_catalog(state.ctx('reader_a'),catalog)
    assert projected.kind=='ok',projected
    assert [(m.metric_id,m.label) for m in projected.value.metrics]==[('m_used','用电量')]
    assert '期末读数' not in projected.value.model_dump_json() and '记录数' not in projected.value.model_dump_json()
    assert projected.value.content_hash==catalog.content_hash

def test_concurrent_publish_one_cas_winner(state,tmp_path):
    setup,_,draft,approval=approved(state,tmp_path);publisher=CatalogPublisher(state.db,state.auth)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:publisher.publish_catalog(draft,approval,setup.context,'cat1'),range(2)))
    assert sorted(r.kind for r in results)==['error','ok']
    assert next(r.error.code for r in results if r.kind=='error')=='version_conflict'
    winner=next(r.value.catalog_release_id for r in results if r.kind=='ok')
    assert active(state)==winner
    with state.db.transaction(write=False) as c:
        assert c.execute(select(func.count()).select_from(m.catalog_releases).where(
            m.catalog_releases.c.workspace_id=='w_demo')).scalar_one()==2

def test_publish_current_policy_recheck_uses_same_connection_and_lock(state,tmp_path,monkeypatch,record_property):
    setup,_,draft,approval=approved(state,tmp_path);barrier=AuthorizationBarrier();ids=[]
    original=state.auth.current;revoking=Event()
    def current(c,context,action=None):
        result=original(c,context,action)
        if context.object_id==setup.context.object_id:
            ids.append(id(c))
            if len(ids)==3:barrier.hold()
        return result
    monkeypatch.setattr(state.auth,'current',current)
    def revoke():
        revoking.set()
        return state.policy(grants=[PolicyEntry(actor_id='owner1',actions=['admin'],metric_ids=[],column_ids=[],row_filters=[])])
    with ThreadPoolExecutor(max_workers=2) as pool:
        publishing=pool.submit(CatalogPublisher(state.db,state.auth).publish_catalog,draft,approval,setup.context,'cat1')
        barrier.wait();revocation=pool.submit(revoke);assert revoking.wait(2)
        try:assert not revocation.done()
        finally:barrier.release.set()
        result=publishing.result(timeout=10);assert result.kind=='ok',result
        assert revocation.result(timeout=10).kind=='ok'
    assert len(ids)>=3 and len(set(ids))==1
    record_property('authorization_connection_count',len(set(ids)))
    assert CatalogPublisher(state.db,state.auth).publish_catalog(draft,approval,setup.context,result.value.catalog_release_id).error.code=='stale_authorization'
