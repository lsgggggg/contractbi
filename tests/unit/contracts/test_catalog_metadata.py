"""E4: trusted metric names, exact projection and stable semantic signatures."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import struct

from contracts.models.registry import TYPES
from openbi.domain.hashing import content_hash, semantic_signature
from openbi.domain.references import validate_graph
from openbi.domain.semantics import validate_domain

PRODUCT = Path(__file__).resolve().parents[3]

def fixture_data():
    spec = importlib.util.spec_from_file_location('e4_fixture', PRODUCT/'tests/unit/contracts/test_contracts.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module.data()


def rejected(fn, rule=None):
    try: fn()
    except ValueError as error:
        if rule is not None: assert rule in str(error), str(error)
        return
    raise AssertionError('invalid metric metadata accepted')


def rehash(catalog):
    catalog['content_hash'] = content_hash('catalog_release', catalog)
    return catalog


def two_metrics():
    rows = fixture_data(); catalog = rows['CatalogRelease']
    second = deepcopy(rows['ContractRecord'])
    second.update(object_id='c_second', metric_id='m_second')
    rows['second_contract'] = second
    catalog['contract_ids'].append('c_second')
    catalog['metrics'].append({'contract_id':'c_second', 'metric_id':'m_second', 'label':'隐藏指标名称'})
    rehash(catalog)
    return rows


def run_cases(evidence_dir):
    """Structural requirements are checked by three real runtimes in one batch."""
    from tools.contracts import check
    base = fixture_data()['CatalogRelease']
    missing = deepcopy(base); del missing['metrics']
    groups = {'metrics_required': [('complete', base, True), ('missing', missing, False)],
              'nonempty_label': []}
    for label, good in [('用电量', True), ('x'*2000, True), ('', False), ('x'*2001, False), (None, False)]:
        value = deepcopy(base); value['metrics'][0]['label'] = label
        groups['nonempty_label'].append(('label-boundary', value, good))
    schema = json.loads((PRODUCT/'contracts/schemas/catalog_release.json').read_text())
    evidence = check._evidence(evidence_dir)
    requests = []; observations = {}
    for group, inputs in groups.items():
        observations[group] = []
        for i, (label, value, expected) in enumerate(inputs):
            requests.append({'name':group+'.'+str(i), 'schema':schema, 'input':value})
            observations[group].append({'input_label':label, 'expected_valid':expected,
                'python_dto':check._dto(TYPES['CatalogRelease'], value),
                'python_jsonschema':check._jsonschema(schema, value)})
    nodes = iter(check._batch( requests, evidence, 'catalog-metadata'))
    cases = []
    for group, vectors in observations.items():
        for vector in vectors: vector['node_ajv2020'] = next(nodes)
        passed = all(vector[engine]['valid'] is vector['expected_valid'] and not vector[engine].get('validator_error')
                     for vector in vectors for engine in ('python_dto','python_jsonschema','node_ajv2020'))
        if group == 'nonempty_label':
            blank = deepcopy(base); blank['metrics'][0]['label'] = ' \t\u3000'
            rejected(lambda:TYPES['CatalogRelease'].validate_python(blank), 'nonblank')
        cases.append({'case_id':'contract.CATALOG.'+group, 'status':'PASS' if passed else 'FAIL',
                      'details':{'vectors':vectors, 'three_runtimes_agree':passed,
                                 'semantic_note':'Whitespace-only names, pair uniqueness/coverage and authorization are typed/domain invariants; JSON Schema remains structural.'}})
    return cases


def pair_coverage():
    rows = two_metrics(); catalog = rows['CatalogRelease']
    validate_domain('CatalogRelease', catalog, rows)
    variants = []
    v=deepcopy(catalog); v['metrics'].pop(); variants.append(v)
    v=deepcopy(catalog); v['metrics'][0]['contract_id']='c_absent'; variants.append(v)
    v=deepcopy(catalog); v['metrics']=[]; variants.append(v)
    v=deepcopy(catalog); v['contract_ids'].append('c_missing'); variants.append(v)
    for value in variants: rejected(lambda value=value:validate_domain('CatalogRelease', rehash(value), rows), 'one-to-one')
    return {'valid_pairs':2, 'invalid_variants':len(variants)}


def metric_contract_identity():
    rows = two_metrics(); catalog = rows['CatalogRelease']
    validate_domain('CatalogRelease', catalog, rows)
    catalog['metrics'][1]['metric_id']='m_wrong'; rehash(catalog)
    TYPES['CatalogRelease'].validate_python(catalog)
    rejected(lambda:validate_domain('CatalogRelease',catalog,rows), 'metric matches contract')
    sample=json.loads((PRODUCT/'contracts/examples/catalog_release/metric-mismatch.json').read_text())
    TYPES[sample['validate_as']].validate_python(sample['object'])
    rejected(lambda:validate_domain(sample['validate_as'],sample['object'],sample['context']), 'metric matches contract')
    return {'trusted_context':'Both contracts checked, including non-first contract; shape alone cannot prove identity.'}


def unique_pairs():
    catalog = two_metrics()['CatalogRelease']
    for field in ('contract_id','metric_id'):
        value=deepcopy(catalog); value['metrics'][1][field]=value['metrics'][0][field]
        rejected(lambda:TYPES['CatalogRelease'].validate_python(value), 'one-to-one')
    value=deepcopy(catalog); value['contract_ids'].append(value['contract_ids'][0])
    rejected(lambda:TYPES['CatalogRelease'].validate_python(value), 'one-to-one')
    return {'duplicates_rejected':['contract_id','metric_id','contract_ids']}


def authorized_projection():
    rows=two_metrics(); source=rows['CatalogRelease']
    allowed=['m_used']
    projected={**deepcopy(source), 'allowed_metric_ids':allowed,
               'allowed_dimension_ids':['d_site','d_day'], 'allowed_column_ids':['f_site','f_day','f_used']}
    projected['metrics']=[deepcopy(m) for m in source['metrics'] if m['metric_id'] in allowed]
    projected['contract_ids']=[m['contract_id'] for m in projected['metrics']]
    validate_domain('AuthorizedCatalog',projected,rows)
    negative=json.loads((PRODUCT/'contracts/auxiliary/examples/AuthorizedCatalog/hidden-metric-invalid.json').read_text())
    rejected(lambda:TYPES[negative['validate_as']].validate_python(negative['object']), 'hidden metric')
    encoded=TYPES['AuthorizedCatalog'].validate_python(projected).model_dump_json()
    assert '隐藏指标名称' not in encoded and 'm_second' not in encoded and 'c_second' not in encoded
    leak=deepcopy(projected); leak['metrics']=deepcopy(source['metrics']); leak['contract_ids']=source['contract_ids']
    rejected(lambda:TYPES['AuthorizedCatalog'].validate_python(leak), 'hidden metric')
    forged=deepcopy(projected); forged['metrics'][0]['label']='forged'
    rejected(lambda:validate_domain('AuthorizedCatalog',forged,rows), 'access_denied')
    return {'hidden_names_disclosed':0, 'source_hash_preserved':projected['content_hash']==source['content_hash'],
            'scope':'Explicit granted IDs are supplied by authorization owner; this test grants no permission.'}


def oracle_hash(catalog):
    payload=json.dumps({k:v for k,v in catalog.items() if k!='content_hash'},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    parts=[b'openbi-catalog-release-v1',payload]
    return 'sha256:'+hashlib.sha256(b''.join(struct.pack('>Q',len(part))+part for part in parts)).hexdigest()


def rename_hash():
    vectors=json.loads((PRODUCT/'contracts/hashing/catalog-metadata-vectors.json').read_text())
    original,renamed=vectors['catalogs']
    for value,expected in zip((original,renamed),vectors['content_hashes'],strict=True):
        assert content_hash('catalog_release',value)==oracle_hash(value)==expected
    assert vectors['content_hashes'][0]!=vectors['content_hashes'][1]
    contract=vectors['contract']; dimensions=vectors['dimensions']; field_types=vectors['field_types']
    first=semantic_signature([contract],dimensions,vectors['authorized_coverage'],field_types)
    assert first==vectors['semantic_signature']
    signatures=[]
    for catalog in (original,renamed):
        TYPES['CatalogRelease'].validate_python(catalog)
        selected=[contract for entry in catalog['metrics'] if entry['contract_id']==contract['object_id'] and entry['metric_id']==contract['metric_id']]
        assert len(selected)==1
        signatures.append(semantic_signature(selected,catalog['dimensions'],vectors['authorized_coverage'],field_types))
    assert signatures==[first,first]
    renamed_dimensions=deepcopy(dimensions); renamed_dimensions[0]['label']='dimension renamed'
    assert semantic_signature([contract],renamed_dimensions,vectors['authorized_coverage'],field_types)==first
    assert original['metrics'][0]['label']!=renamed['metrics'][0]['label']
    assert set(original)==set(renamed)
    assert {k:v for k,v in original.items() if k not in ('metrics','content_hash')} == {k:v for k,v in renamed.items() if k not in ('metrics','content_hash')}
    return {'catalog_hashes':vectors['content_hashes'], 'semantic_signature':first,
            'names_excluded_from_semantics':True}


def reference_graph():
    graph=json.loads((PRODUCT/'contracts/references/graphs/full_graph.json').read_text())
    validate_graph(graph)
    catalog=next(v for v in graph if v.get('schema_version')=='openbi/catalog_release/v1')
    catalog['metrics'][0]['metric_id']='m_bad'; rehash(catalog)
    rejected(lambda:validate_graph(graph))
    return {'valid_graph':'closed', 'mismatched_pair':'rejected'}


def result_label_source():
    rows=fixture_data(); result=rows['ResultEnvelope']
    validate_domain('ResultEnvelope',result,rows)
    result['columns'][0]['label']='physical_column_name'
    rejected(lambda:validate_domain('ResultEnvelope',result,rows), 'pinned catalog')
    rows['CatalogRelease']['metrics'][0]['label']='新业务名称'; rehash(rows['CatalogRelease'])
    result['columns'][0]['label']='新业务名称'; validate_domain('ResultEnvelope',result,rows)
    result['pins']={**result['pins'],'catalog_release_id':'cat_other'}
    rejected(lambda:validate_domain('ResultEnvelope',result,rows), 'version matches pins')
    return {'trusted_source':'Pinned CatalogRelease.metrics, never physical name, request title or oracle.'}


def array_order():
    rows=two_metrics(); catalog=rows['CatalogRelease']; original=catalog['content_hash']
    catalog['metrics'].reverse(); rehash(catalog); validate_domain('CatalogRelease',catalog,rows)
    assert original!=catalog['content_hash']
    return {'normalization':'Array order preserved, matching dimensions and openbi-canon-v1.'}


def case_functions():
    return {'contract.CATALOG.'+name:fn for name,fn in (
        ('pair_coverage',pair_coverage), ('metric_contract_identity',metric_contract_identity),
        ('unique_pairs',unique_pairs), ('authorized_projection',authorized_projection),
        ('rename_hash',rename_hash), ('reference_graph',reference_graph),
        ('result_label_source',result_label_source), ('array_order',array_order))}


import pytest


@pytest.mark.parametrize("case", list(case_functions().values()),
                         ids=[key.removeprefix("contract.") for key in case_functions()])
def test_contract_case(case):
    case()


def test_structural_vectors_across_runtimes(tmp_path):
    rows = run_cases(tmp_path)
    assert rows and all(row["status"] == "PASS" for row in rows), rows
