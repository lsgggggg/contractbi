import json
import pytest
from fixtures import PRODUCT, catalog_inputs
from tests.integration.onboarding.test_services import file_service
from openbi.catalog.metrics import catalog_configuration, parse_configuration
from openbi.catalog.release import CatalogService
from openbi.onboarding.manual_confirmation import ManualConfirmation
from openbi.domain.contracts import ImportInput, CatalogApproval, CatalogInspectInput, CatalogPublishInput
from openbi.domain.hashing import bytes_hash, content_hash, canonical_json
from openbi.domain.semantics import validate_domain


def approval_for(repo,draft):
    contracts=repo.contracts(repo.workspace,draft.contract_ids)
    return CatalogApproval(draft_id=draft.draft_id,draft_hash=draft.content_hash,contract_ids=draft.contract_ids,
        evidence_ids=sorted({ref.evidence_id for c in contracts for ref in c.evidence}),
        decision='confirm',note='Explicit metric names and complete semantic evidence reviewed')


def publish_import(repo,ctx,imports):
    loaded=imports.import_data(ImportInput(resource_ref='res_data',manifest_ref='res_manifest'),ctx)
    assert loaded.kind=='ok',loaded
    service=CatalogService(repo,repo)
    inspected=service.inspect_catalog(CatalogInspectInput(draft_id=loaded.value.catalog_draft_id),ctx)
    assert inspected.kind=='ok' and inspected.value.diagnostics==[],inspected
    draft=inspected.value.draft
    confirmed=ManualConfirmation(repo).confirm_catalog(approval_for(repo,draft),ctx)
    assert confirmed.kind=='ok',confirmed
    result=service.publish_catalog_request(CatalogPublishInput(draft_id=draft.draft_id,
        confirmation_id=confirmed.value.confirmation_id,base_catalog_release_id=None),ctx)
    assert result.kind=='ok',result
    release=repo.releases[result.value.catalog_release_id]
    contracts=repo.contracts(repo.workspace,release.contract_ids)
    validate_domain('CatalogRelease',release.model_dump(mode='json'),{c.object_id:c.model_dump(mode='json') for c in contracts})
    assert all(next(c for c in contracts if c.object_id==m.contract_id).metric_id==m.metric_id for m in release.metrics)
    return loaded.value,draft,release


@pytest.mark.parametrize('slug',['missing_configuration','bound_hash','oracle_labels','explicit_rename',
                                'import_energy','import_parcel','reconfiguration','approval_definition','configuration_tamper'])
def test_metric_names(slug,tmp_path):
    if slug=='bound_hash':
        repo,ctx,draft,contracts,_=catalog_inputs('parcel-demo')
        configuration=catalog_configuration(draft,contracts,repo,ctx.workspace_id)
        value=configuration.model_dump(mode='json');value['metrics'][0]['label']='另一个名称'
        assert content_hash('catalog_release',value)!=configuration.content_hash
        return
    if slug=='oracle_labels':
        oracle=json.loads((PRODUCT/'tests/oracles/energy-tiny.json').read_text())
        repo,ctx,draft,contracts,_=catalog_inputs('energy-demo')
        names={entry.metric_id:entry.label for entry in catalog_configuration(draft,contracts,repo,ctx.workspace_id).metrics}
        assert names=={'m_used':'用电量','m_meter_end':'期末读数','m_rows':'记录数'}
        for expected in oracle['questions'].values():
            for column in expected['expected_columns']:
                if column['field_id']=='value':assert column['label']==names[expected['proposal']['metric_ids'][0]]
        return
    repo,ctx,imports,_=file_service(tmp_path,'energy-demo' if slug=='import_energy' else 'parcel-demo')
    if slug=='missing_configuration':
        imports.configuration=None
        loaded=imports.import_data(ImportInput(resource_ref='res_data',manifest_ref='res_manifest'),ctx)
        assert loaded.kind=='ok'
        draft=repo.drafts[loaded.value.catalog_draft_id]
        inspected=CatalogService(repo,repo).inspect_catalog(CatalogInspectInput(draft_id=draft.draft_id),ctx)
        assert inspected.value.diagnostics==['invalid_contract']
        result=ManualConfirmation(repo).confirm_catalog(approval_for(repo,draft),ctx)
        assert result.kind=='error' and result.error.code=='invalid_contract'
        assert not repo.confirmations and repo.active is None and repo.publish_calls==0
        return
    if slug=='explicit_rename':
        value=imports.configuration.model_dump(mode='json')
        value['metrics'][0]['label']='管理员明确给出的业务名称'
        value['content_hash']=content_hash('catalog_release',value)
        imports.configuration=parse_configuration(canonical_json(value))
    loaded,draft,release=publish_import(repo,ctx,imports)
    names={entry.metric_id:entry.label for entry in release.metrics}
    expected={'m_used':'用电量','m_meter_end':'期末读数','m_rows':'记录数'} if slug=='import_energy' else {'m_parcels':'配送件数','m_receipts':'记录数'}
    if slug=='explicit_rename':expected['m_parcels']='管理员明确给出的业务名称'
    assert names==expected
    if slug=='reconfiguration':
        value=imports.configuration.model_dump(mode='json');value['metrics'][0]['label']='变更名称'
        value['content_hash']=content_hash('catalog_release',value)
        imports.configuration=parse_configuration(canonical_json(value))
        result=imports.import_data(ImportInput(resource_ref='res_data',manifest_ref='res_manifest'),ctx)
        assert result.kind=='error' and result.error.code=='idempotency_conflict'
        assert len(repo.drafts)==1 and repo.active==release.object_id
    elif slug=='approval_definition':
        import subprocess,sys
        service=CatalogService(repo,repo)
        inspection=service.inspect_catalog(CatalogInspectInput(draft_id=draft.draft_id),ctx).value
        configuration=catalog_configuration(draft,repo.contracts(repo.workspace,draft.contract_ids),repo,repo.workspace)
        inspected_file=tmp_path/'inspection.json';configuration_file=tmp_path/'configuration.json'
        inspected_file.write_bytes(canonical_json(inspection.model_dump(mode='json')))
        configuration_file.write_bytes(canonical_json(configuration.model_dump(mode='json')))
        args=[sys.executable,str(PRODUCT/'tests/support/onboarding/admin_inputs.py'),'approve',
              '--inspection',str(inspected_file),'--configuration',str(configuration_file),'--note','Reviewed names']
        prepared=subprocess.run([*args,'--output',str(tmp_path/'review-valid')],capture_output=True,timeout=30)
        assert prepared.returncode==0,prepared.stderr.decode()
        value=configuration.model_dump(mode='json');value['metrics'][0]['label']='Different reviewed name'
        value['content_hash']=content_hash('catalog_release',value)
        configuration_file.write_bytes(canonical_json(value))
        rejected=subprocess.run([*args,'--output',str(tmp_path/'review-invalid')],capture_output=True,timeout=30)
        assert rejected.returncode!=0 and not (tmp_path/'review-invalid/05-confirm.json').exists()
        request=approval_for(repo,draft)
        request=request.model_copy(update={'evidence_ids':[identifier for identifier in request.evidence_ids if not identifier.startswith('definition_')]})
        count=len(repo.confirmations)
        result=ManualConfirmation(repo).confirm_catalog(request,ctx)
        assert result.kind=='error' and result.error.code=='invalid_contract' and len(repo.confirmations)==count
        assert repo.active==release.object_id
    elif slug=='configuration_tamper':
        contracts=repo.contracts(repo.workspace,draft.contract_ids)
        reference=next(ref for ref in contracts[0].evidence if ref.kind=='definition')
        evidence=repo.evidence(repo.workspace,reference.evidence_id)
        repo.blobs[(repo.workspace,evidence.content_artifact_id)]=b'{}'
        calls=repo.publish_calls
        result=CatalogService(repo,repo).publish_catalog(draft,repo.confirmation(repo.workspace,next(iter(repo.confirmations))),ctx,release.object_id)
        assert result.kind=='error' and result.error.code=='invalid_contract'
        assert repo.active==release.object_id and repo.publish_calls==calls
