"""Independent boundary and field-level semantic counterexamples from frozen v4."""
from __future__ import annotations
import copy
import hashlib
import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from pydantic import TypeAdapter

PRODUCT = Path(__file__).resolve().parents[3]
sys.path[:0]=[str(PRODUCT),str(PRODUCT/'src')]
from contracts.models.common import ID, Hash, DecimalText, Date, Instant, Int
from contracts.models.registry import TYPES, ROOT_NAMES, AUX_NAMES
from openbi.domain.semantics import validate_domain
from openbi.domain.hashing import content_hash
spec=importlib.util.spec_from_file_location('contract_fixture_inputs',PRODUCT/'tests/fixtures/contracts/build_fixtures.py')
fixture_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture_module)


def data():
    rows=fixture_module.fixtures()
    for name,kind in [('CatalogRelease','catalog_release'),('PolicyRelease','policy_release'),('DocumentVersion','document_version')]:
        rows[name]['content_hash']=content_hash(kind,rows[name])
    rows['DashboardReadView']['version']=rows['DocumentVersion']
    rows['PolicyPublishInput']['policy']=rows['PolicyRelease']
    rows['AuthorizedCatalog'].update(rows['CatalogRelease'])
    return rows


def reject(fn):
    try: fn()
    except (ValueError,TypeError,KeyError): return
    raise AssertionError('forbidden value accepted')


def _validate(annotation,value):
    return TypeAdapter(annotation).validate_json(json.dumps(value,ensure_ascii=False,allow_nan=False))


def ids():
    for v in ['a','a'*64,'a-z_0']: assert _validate(ID,v)==v
    for v in ['', 'a'*65,'A','0a','中文','a\n','a\r','a\u2028','a\u2029','a/1','a b',True,1,None]: reject(lambda v=v:_validate(ID,v))
    _validate(Hash,'sha256:'+'a'*64)
    for v in ['sha256:'+'A'*64,'sha256:'+'0'*63,'sha256:'+'0'*64+'\n']:
        reject(lambda v=v:_validate(Hash,v))


def decimals():
    for v in ['0','-0','72.00','-19.125','9007199254740991000.01']: assert _validate(DecimalText,v)==v
    for v in ['1e3','NaN','Infinity','01','1.','+1','1\n',72.00,True,None]: reject(lambda v=v:_validate(DecimalText,v))


def dates():
    _validate(Date,'2024-02-29'); _validate(Instant,'2026-09-30T16:00:00.123Z')
    for v in ['2025-02-29','2026-13-01','2026-1-01','2026-01-01\n']: reject(lambda v=v:_validate(Date,v))
    for v in ['2026-09-30T16:00:00+00:00','2026-09-30T24:00:00Z','2026-02-30T01:00:00Z']: reject(lambda v=v:_validate(Instant,v))
    t=data()['TimeWindow'];t['timezone']='Not/A_Zone';reject(lambda:TYPES['TimeWindow'].validate_json(json.dumps(t)))


def nested_extra():
    rows=data()
    for name in ROOT_NAMES:
        v=copy.deepcopy(rows[name]);v['provenance']['sql']='must not be accepted'
        reject(lambda name=name,v=v:TYPES[name].validate_json(json.dumps(v)))
    for name in ['RuntimeSettings','ResultEnvelope','RequestSubmission']:
        v=copy.deepcopy(rows[name]);
        if name=='RuntimeSettings':v['query']['secret_ref']='hidden'
        elif name=='ResultEnvelope':v['columns'][0]['extra']='hidden'
        else:v['payload']['actor_id']='owner1'
        reject(lambda name=name,v=v:TYPES[name].validate_json(json.dumps(v)))


def integers():
    for v in [-9007199254740991,0,9007199254740991]:_validate(Int,v)
    for v in [True,False,1.0,'1',9007199254740992,-9007199254740992]:reject(lambda v=v:_validate(Int,v))
    v=data()['ConnectionSpec'];v['read_only']=1;reject(lambda:TYPES['ConnectionSpec'].validate_json(json.dumps(v)))
    v=data()['PolicyRelease'];v['grants'][0]['actions']=['admin','admin'];reject(lambda:TYPES['PolicyRelease'].validate_json(json.dumps(v)))


def omission():
    v=data()['RequestProposal'];v.pop('title');obj=TYPES['RequestProposal'].validate_json(json.dumps(v));assert 'title' not in obj.model_dump(mode='json')
    v['title']=None;reject(lambda:TYPES['RequestProposal'].validate_json(json.dumps(v)))
    v=data()['RequestProposal'];v['time']=None;TYPES['RequestProposal'].validate_json(json.dumps(v));v.pop('time');reject(lambda:TYPES['RequestProposal'].validate_json(json.dumps(v)))
    v=data()['ConnectionSpec'];TYPES['ConnectionSpec'].validate_json(json.dumps(v));v['secret_ref']=None;reject(lambda:TYPES['ConnectionSpec'].validate_json(json.dumps(v)))


def roundtrip():
    rows=data()
    assert set(rows)==set(ROOT_NAMES+AUX_NAMES)
    for name in ROOT_NAMES+AUX_NAMES:
        obj=TYPES[name].validate_json(json.dumps(rows[name],ensure_ascii=False))
        encoded=obj.model_dump_json()
        assert json.loads(encoded)==rows[name],name
        assert TYPES[name].validate_json(encoded).model_dump(mode='json')==rows[name],name


def semantic_vectors():
    rows=data(); vectors={}
    def case(name,mutate,context_mutate=None,as_type=None):
        value=copy.deepcopy(rows[name]);ctx=copy.deepcopy(rows);mutate(value)
        if context_mutate:context_mutate(ctx)
        vectors[name]=(as_type or name,value,ctx)
    case('ConnectionSpec',lambda v:v.update(location_ref='file:///etc/passwd'))
    case('SourceSnapshot',lambda v:v['tables'][0].update(primary_key=['missing_column']))
    case('ContractRecord',lambda v:v.update(family='snapshot'))
    case('CatalogRelease',lambda v:None,lambda ctx:ctx['ContractRecord'].update(confirmation='draft'))
    case('AccessContext',lambda v:None,as_type='RequestSubmission')
    case('PolicyRelease',lambda v:v['grants'][0].update(actions=['admin','query']))
    case('RequestSubmission',lambda v:v.update(mode='live'))
    case('RequestProposal',lambda v:v.update(sql='SELECT 1'))
    case('EditProposal',lambda v:v['action'].update(bindings=[]))
    case('ClarificationSet',lambda v:v.update(answered=[{'question_id':'question1','option_id':'map'}]))
    case('GovernedPlan',lambda v:v.update(dependencies=[{'from':'query1','to':'query1'}]))
    case('QueryIR',lambda v:v.update(metric_id='m_meter_end'))
    case('ExecutionBundle',lambda v:v['parameters'].pop())
    case('QueryEvidence',lambda v:v.update(parameters=[]))
    case('ResultEnvelope',lambda v:v.update(rows=[[72]]))
    case('FactSet',lambda v:v['facts'][0].update(value='73.00'))
    case('DashboardDocument',lambda v:v['widgets'][0]['bindings'][0].update(field_id='missing_field'))
    def change_version(v):
        v.update(change_kind='restyle',parent_version_id='ver1',base_version_id='ver1')
        v['content_hash']=content_hash('document_version',v)
    case('DocumentVersion',change_version)
    case('JobSnapshot',lambda v:v['outputs'].update(version_id=None))
    case('TaskEvent',lambda v:v.update(seq=7))
    return vectors


def semantic_case(name):
    rows=data();validate_domain(name,rows[name],rows)
    typ,value,context=semantic_vectors()[name]
    reject(lambda:validate_domain(typ,value,context))


def extra_case(identifier):
    rows=data()
    if identifier=='time_range':
        v=rows['TimeWindow'];v['start']='2026-10-02';reject(lambda:validate_domain('TimeWindow',v))
    elif identifier=='restyle_empty':
        v=rows['EditProposal'];v['action']={'kind':'restyle'};reject(lambda:validate_domain('EditProposal',v,rows))
    elif identifier=='probe_limit':
        v=rows['ExecutionBundle'];v['probe_max_rows']=1000;reject(lambda:validate_domain('ExecutionBundle',v))
    elif identifier=='fact_unknown_scalar':
        result=rows['ResultEnvelope'];result['completeness']['status']='coverage_unknown'
        fact=rows['FactSet'];fact['completeness']=copy.deepcopy(result['completeness']);reject(lambda:validate_domain('FactSet',fact,rows))
    elif identifier=='cell_duplicate':
        v=rows['ResultEnvelope'];v['cell_quality']*=2;reject(lambda:validate_domain('ResultEnvelope',v))
    elif identifier=='grid_overlap':
        v=rows['DashboardDocument'];second=copy.deepcopy(v['widgets'][0]);second['widget_id']='widget2';v['widgets'].append(second);reject(lambda:validate_domain('DashboardDocument',v,rows))
    elif identifier=='table_order':
        v=rows['DashboardDocument'];v['widgets'][0]['type']='table';v['widgets'][0]['bindings']=[{'role':'value','field_id':'value'}];reject(lambda:validate_domain('DashboardDocument',v,rows))
    elif identifier=='line_time_order':
        v=rows['DashboardDocument'];w=v['widgets'][0];w['type']='line';w['bindings']=[{'role':'x','field_id':'d_time'},{'role':'y','field_id':'value'}]
        r=rows['ResultEnvelope'];r['columns']=[{'field_id':'d_time','label':'time','logical_type':'datetime','nullable':False,'unit':None},r['columns'][0]]
        r['rows']=[['2026-01-01T00:00:00Z','1.0'],['2026-01-01T00:00:00.1Z','2.0']];r['row_count']=2;r['cell_quality']=[{'row_index':i,'field_id':'value','status':'complete'} for i in range(2)]
        validate_domain('ResultEnvelope',r);validate_domain('DashboardDocument',v,rows)
        r['rows'].reverse();reject(lambda:validate_domain('DashboardDocument',v,rows))
        r['rows']=[['2026-01-01T00:00:00.0000001Z','1.0'],['2026-01-01T00:00:00.0000002Z','2.0']]
        validate_domain('DashboardDocument',v,rows)
        r['rows'][1][0]='2026-01-01T00:00:00.00000010Z';reject(lambda:validate_domain('DashboardDocument',v,rows))
    elif identifier=='session_actor':
        for v in [{'workspace_id':'w_demo','identity_mode':'synthetic'},{'workspace_id':None,'identity_mode':'local_owner','actor_id':'owner1'}]:reject(lambda v=v:validate_domain('SessionCreateInput',v))
    elif identifier=='usage_unknown':
        v=rows['BudgetReceipt'];v.update(usage_status='unknown',input_tokens=0,output_tokens=0);reject(lambda:validate_domain('BudgetReceipt',v))
    elif identifier=='execution_result':
        v=rows['ExecutionRecord'];v['result_id']=None;reject(lambda:validate_domain('ExecutionRecord',v))
    elif identifier=='binding_cas':
        v=rows['RunBinding'];v['revision']=3;reject(lambda:validate_domain('RunBinding',v,rows))
    elif identifier=='view_no_leak':
        v=rows['DashboardReadView'];v['binding']=None;v['binding_revision']=0;reject(lambda:validate_domain('DashboardReadView',v))
    elif identifier=='artifact_discriminator':
        v=rows['ArtifactRecord'];v['record_type']='resource_record';reject(lambda:validate_domain('ArtifactRecord',v))
    else:raise AssertionError(identifier)

EXTRA=('line_time_order','time_range','restyle_empty','probe_limit','fact_unknown_scalar','cell_duplicate','grid_overlap','table_order','session_actor','usage_unknown','execution_result','binding_cas','view_no_leak','artifact_discriminator')

def case_functions():
    result={'contract.U01':ids,'contract.U02':decimals,'contract.U03':dates,'contract.U04':nested_extra,'contract.U11':integers,'contract.U12':omission,'contract.G03':roundtrip}
    for name in ROOT_NAMES:result['contract.SEMANTIC.'+name]=lambda name=name:semantic_case(name)
    for identifier in EXTRA:result['contract.SEMANTIC.'+identifier]=lambda identifier=identifier:extra_case(identifier)
    return result


def persist_vectors(output_dir):
    output=Path(output_dir).resolve()
    comparisons=[]
    for name,(typ,value,ctx) in semantic_vectors().items():
        kind=data()[name]['schema_version'].split('/')[1]
        relative=Path('contracts/examples')/kind/'semantic-invalid.json'
        path=output/relative
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps({'validate_as':typ,'object':value,'context':ctx,'expected':'reject'},ensure_ascii=False,indent=2)+'\n')
        frozen=PRODUCT/relative
        assert frozen.is_file() and not frozen.is_symlink()
        assert path.read_bytes()==frozen.read_bytes(), 'semantic vector drift: '+name
        comparisons.append({'type':name,'candidate_path':relative.as_posix(),
                            'sha256':hashlib.sha256(frozen.read_bytes()).hexdigest(),'byte_identical':True})
    return comparisons



def test_semantic_fixture_bytes(tmp_path):
    persist_vectors(tmp_path)


import pytest


@pytest.mark.parametrize("case", list(case_functions().values()),
                         ids=[key.removeprefix("contract.") for key in case_functions()])
def test_contract_case(case):
    case()
