import pytest
from fixtures import catalog_inputs
from openbi.catalog.metrics import catalog_configuration, parse_configuration, validate_configuration
from openbi.connections.errors import IngestionError
from openbi.domain.hashing import canonical_json, content_hash
from openbi.domain.semantics import ContractViolation


@pytest.mark.parametrize('slug', ['missing_label','empty_label','blank_label','duplicate_metric_id',
                                'duplicate_contract_id','missing_metric','contract_mismatch'])
def test_metric_configuration(slug):
    repo,ctx,draft,contracts,_=catalog_inputs('parcel-demo')
    value=catalog_configuration(draft,contracts,repo,ctx.workspace_id).model_dump(mode='json')
    if slug=='missing_label':del value['metrics'][0]['label']
    elif slug=='empty_label':value['metrics'][0]['label']=''
    elif slug=='blank_label':value['metrics'][0]['label']=' \t\n'
    elif slug=='duplicate_metric_id':value['metrics'][0]['metric_id']=value['metrics'][1]['metric_id']
    elif slug=='duplicate_contract_id':value['metrics'][0]['contract_id']=value['metrics'][1]['contract_id']
    elif slug=='missing_metric':value['metrics'].pop()
    else:value['metrics'][0]['metric_id']='m_unrelated'
    value['content_hash']=content_hash('catalog_release',value)
    with pytest.raises((IngestionError,ContractViolation)) as rejected:
        configuration=parse_configuration(canonical_json(value))
        validate_configuration(configuration,contracts,draft,ctx.workspace_id)
    assert rejected.value.code=='invalid_contract'
    assert repo.active is None and not repo.confirmations and repo.publish_calls==0
