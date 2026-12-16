import json
import pytest
from fixtures import source_inputs,catalog_inputs,PRODUCT,raw_pack
from openbi.domain.contracts import ContractRecord,RequestProposal,EditProposal,PolicyRelease,ResourceRegisterInput,SamplePackManifest,QueryIR
from openbi.domain.contracts.registry import TYPES
from openbi.domain.hashing import canonical_json,content_hash
from openbi.domain.semantics import validate_domain,ContractViolation
from openbi.onboarding.manifest import parse_manifest
from openbi.connections.snapshot import snapshot
from openbi.connections.errors import IngestionError


def manifest_contract(name):
    # A missing shared adapter remains a failure, never a fabricated PASS.
    return parse_manifest((PRODUCT/'samples'/name/'pack.yaml').read_bytes())


@pytest.mark.parametrize('name',['energy-demo','parcel-demo'])
def test_manifest(name):
    manifest=manifest_contract(name)
    assert isinstance(manifest,SamplePackManifest) and manifest.pack_id==name
    value=manifest.model_dump(mode='json');value['unrecognized']=True
    with pytest.raises(IngestionError):parse_manifest(canonical_json(value))


@pytest.mark.parametrize('slug',['connection','snapshot','contract','catalog','unknown_version','hidden_column'])
def test_shared(slug):
    connection,tables=source_inputs();source=snapshot(connection,tables,'snap_contract')
    if slug=='connection':
        validate_domain('ConnectionSpec',connection.model_dump(mode='json'),{'SourceSnapshot':source.model_dump(mode='json')})
        assert connection.location_ref=='res_data' and connection.sample_limit==0
    elif slug=='snapshot':
        validate_domain('SourceSnapshot',source.model_dump(mode='json'))
        assert sum(t.row_count for t in source.tables)==15 and all(t.uniqueness=='verified_full' for t in source.tables)
    elif slug=='contract':
        for item in raw_pack()['contracts']:
            ContractRecord.model_validate_json(canonical_json(item));validate_domain('ContractRecord',item)
            if item['family']=='snapshot':
                assert {d['dimension_id']:d['operators'] for d in item['dimension_ops']}=={'d_site':['sum'],'d_day':['period_end']}
                invalid=json.loads(canonical_json(item))
                next(d for d in invalid['dimension_ops'] if d['dimension_id']==invalid['time']['dimension_id'])['operators']=['sum']
                with pytest.raises(ContractViolation) as rejected:
                    validate_domain('ContractRecord',invalid)
                assert rejected.value.code=='illegal_aggregation'
    elif slug=='catalog':
        repo,ctx,draft,contracts,approval=catalog_inputs('parcel-demo')
        from openbi.catalog.release import CatalogService
        result=CatalogService(repo,repo).publish_catalog(draft,approval,ctx,None)
        assert result.kind=='ok';validate_domain('CatalogRelease',repo.releases[result.value.catalog_release_id].model_dump(mode='json'))
    elif slug=='unknown_version':
        value=connection.model_dump(mode='json');value['schema_version']='openbi/connection_spec/v2'
        with pytest.raises(ValueError):TYPES['ConnectionSpec'].validate_json(canonical_json(value))
    else:
        value=source.model_dump(mode='json');value['tables'][0]['columns'].append({'column_id':'f_hidden','physical_name':'secret_cost','logical_type':'decimal','nullable':False})
        with pytest.raises(ContractViolation):validate_domain('ConnectionSpec',connection.model_dump(mode='json'),{'SourceSnapshot':value})


@pytest.mark.parametrize('number',range(1,17),ids=[f'Q{i:02d}' for i in range(1,17)])
def test_scenarios(number):
    value=json.loads((PRODUCT/'tests/fixtures/onboarding/proposals'/f'Q{number:02d}.json').read_text())
    RequestProposal.model_validate_json(canonical_json(value['proposal']))
    if number==15:
        for edit in value['edits']:EditProposal.model_validate_json(canonical_json(edit))
    if number==16:
        assert value['driver_query_calls']==0 and value['error']=='illegal_aggregation'
        contract=next(c for c in raw_pack()['contracts'] if c['metric_id']=='m_meter_end')
        proposal=value['proposal']
        ir=QueryIR(schema_version='openbi/query_ir/v1',object_id='query_q16',workspace_id='w_demo',
            provenance=proposal['provenance'],plan_id='plan_q16',source_snapshot_id=contract['source_snapshot_id'],
            metric_id='m_meter_end',operator='sum',dimension_ids=[],filters=[],time=proposal['time'],
            order_by=[],limit=1000,policy_context_id='ctx_fixture',coverage=None)
        query_calls=[]
        with pytest.raises(ContractViolation) as rejected:
            validate_domain('QueryIR',ir.model_dump(mode='json'),{'ContractRecord':contract})
            query_calls.append(ir.object_id)
        assert rejected.value.code=='illegal_aggregation' and query_calls==[]
    else:assert all(len(row)==len(value['expected_columns']) for row in value['expected_rows'])


@pytest.mark.parametrize('number',range(1,9),ids=[f'V{i}' for i in range(1,9)])
def test_variation_contract(number):
    value=json.loads((PRODUCT/'tests/fixtures/onboarding/variations'/f'V{number}.json').read_text())
    for submission in value['submissions']:TYPES['RequestSubmission'].validate_json(canonical_json(submission))
    assert value['case_id']==f'V{number}' and 'expected' in value
