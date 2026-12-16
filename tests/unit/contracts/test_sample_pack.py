"""R3: real read-only consumers, three-runtime boundaries and snapshot semantics."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path

PRODUCT = Path(__file__).resolve().parents[3]


def vectors():
    base = json.loads((PRODUCT / 'contracts/auxiliary/examples/SamplePackManifest/valid.json').read_text())
    groups = {}
    def add(group, label, value, valid):
        groups.setdefault(group, []).append((label, value, valid))
    def field(group, key, good, bad):
        for i, value in enumerate(good):
            add(group, 'valid-' + str(i), {**deepcopy(base), key: value}, True)
        for i, value in enumerate(bad):
            add(group, 'invalid-' + str(i), {**deepcopy(base), key: value}, False)
    field('pack_id', 'pack_id', ['energy-demo', 'a', 'a' * 64],
          ['', 'A-demo', 'a_demo', 'a/b', 'a' * 65, 'a\n', 1])
    field('pack_version', 'pack_version', ['0.1.0', '1.2.3-rc.1+build.09', '0.0.0'],
          ['1.2', '01.2.3', '1.2.03', '1.2.3-01', '1.2.3+', '1.2.3\n', 1])
    field('reference_clock', 'reference_clock',
          ['2026-10-01T00:00:00+08:00', '2026-09-30T16:00:00Z', '2024-02-29T23:59:59.123-05:30'],
          ['2026-10-01T00:00:00', '2026-02-29T00:00:00+08:00', '2026-10-01T24:00:00+08:00',
           '2026-10-01T00:00:60+08:00', '2026-10-01T00:00:00+24:00', '2026-10-01T00:00:00+08:60',
           '2026-10-01T00:00:00+08:00\n', None])
    for i, value in enumerate(['data/input.csv', 'input.csv', 'data/a-b_1.csv']):
        item = deepcopy(base); item['files'][0]['relative_path'] = value
        add('paths', 'valid-' + str(i), item, True)
    forbidden = ['/private/input.csv', '../input.csv', 'data/../input.csv', 'data/..',
                 'C:/input.csv', 'data\\..\\input.csv', 'https://example.invalid/data.csv',
                 'data/line\n.csv', 'data/\x00.csv', '']
    for location in ('file', 'scenario', 'attribution'):
        for i, value in enumerate(forbidden):
            item = deepcopy(base)
            if location == 'file': item['files'][0]['relative_path'] = value
            elif location == 'scenario': item['scenario_refs'] = [value]
            else: item['provenance']['attribution_ref'] = value
            add('paths', location + '-' + str(i), item, False)
    add('required_fields', 'complete', deepcopy(base), True)
    for name in base:
        item = deepcopy(base); del item[name]
        add('required_fields', 'missing-' + name, item, False)
    for field_name in ('files', 'columns', 'primary_keys', 'contracts', 'dimensions'):
        item = deepcopy(base); item[field_name][0]['extra'] = 'forbidden'
        add('required_fields', 'extra-' + field_name, item, False)
    for field_name in ('policy_template', 'provenance'):
        item = deepcopy(base); item[field_name]['extra'] = 'forbidden'
        add('required_fields', 'extra-' + field_name, item, False)
    add('strict_values', 'typed', deepcopy(base), True)
    for key, value in [('schema_version', 'openbi/sample_pack/v2'), ('profile', 'standard'),
                       ('seed', True), ('seed', 9007199254740992),
                       ('timezone', 'Not/A_Zone')]:
        item = deepcopy(base); item[key] = value
        add('strict_values', key + '-' + str(value), item, False)
    for key, value in [('sha256', 'sha256:' + '0' * 64), ('sha256', 'A' * 64),
                       ('encoding', 'utf-16'), ('format', 'parquet')]:
        item = deepcopy(base); item['files'][0][key] = value
        add('strict_values', 'file-' + key + '-' + str(value), item, False)
    item = deepcopy(base); item['provenance']['origin'] = 'user'
    add('strict_values', 'origin', item, False)
    item = deepcopy(base); item['contracts'] = [{'metric_id': 'm_used'}]
    add('strict_values', 'contract-definition-reused', item, False)
    item = deepcopy(base); item['dimensions'][0]['field']['column_id'] = 'Bad ID'
    add('strict_values', 'dimension-definition-reused', item, False)
    return groups


def run_cases(evidence_dir):
    from tools.contracts import check
    from contracts.models.registry import TYPES
    from openbi.domain.contracts import SamplePackManifest
    from openbi.domain.contracts.registry import TYPES as PUBLIC_TYPES
    from openbi.onboarding.manifest import parse_manifest
    evidence = check._evidence(evidence_dir)
    schema = json.loads((PRODUCT / 'contracts/auxiliary/SamplePackManifest.schema.json').read_text())
    inputs = {}
    consumer_hashes = {}
    for pack in ('energy-demo', 'parcel-demo'):
        source = PRODUCT / 'samples' / pack / 'pack.yaml'
        before = source.read_bytes(); value = json.loads(before)
        identifier = 'contract.SAMPLE.' + pack.replace('-', '_') + '.valid'
        inputs[identifier] = [(pack, value, True)]
        actual = parse_manifest(before)
        assert isinstance(actual, SamplePackManifest)
        assert actual.model_dump(mode='json') == value
        assert PUBLIC_TYPES['SamplePackManifest'].validate_json(actual.model_dump_json()).model_dump(mode='json') == value
        assert source.read_bytes() == before
        consumer_hashes[identifier] = hashlib.sha256(before).hexdigest()
    for name, values in vectors().items(): inputs['contract.SAMPLE.' + name] = values
    requests = []
    rows = {}
    for identifier, values in inputs.items():
        rows[identifier] = []
        for ordinal, (label, value, expected) in enumerate(values):
            name = identifier + '.' + str(ordinal)
            requests.append({'name': name, 'schema': schema, 'input': value})
            rows[identifier].append({'label': label, 'expected_valid': expected,
                                    'python_dto': check._dto(TYPES['SamplePackManifest'], value),
                                    'python_jsonschema': check._jsonschema(schema, value)})
    node = iter(check._batch( requests, evidence, 'sample-pack'))
    cases = []
    for identifier, observations in rows.items():
        for observation in observations: observation['node_ajv2020'] = next(node)
        passed = all(engine['valid'] is observation['expected_valid'] and not engine.get('validator_error')
                     for observation in observations for engine in (observation['python_dto'], observation['python_jsonschema'], observation['node_ajv2020']))
        details = {'vectors': observations, 'three_runtimes_agree': passed}
        if identifier == 'contract.SAMPLE.strict_values':
            value = deepcopy(inputs[identifier][0][1]); value['seed'] = 1.0
            # JSON Schema integer is a mathematical number classification;
            # typed Python DTOs additionally reject a floating input token.
            # Preserve that strict boundary rather than coercing the DTO.
            dto = check._dto(TYPES['SamplePackManifest'], value)
            json_schema = check._jsonschema(schema, value)
            extra = check._batch( [{'name': 'integral-float', 'schema': schema, 'input': value}], evidence, 'integral-float')[0]
            float_passed = dto['valid'] is False and json_schema['valid'] is True and extra['valid'] is True
            float_passed = float_passed and not any(engine.get('validator_error') for engine in (dto, json_schema, extra))
            try: parse_manifest(json.dumps(value).encode())
            except ValueError: parser_rejected = True
            else: parser_rejected = False
            passed = passed and float_passed and parser_rejected
            details['integral_float_boundary'] = {
                'expected': {'python_dto': False, 'python_jsonschema': True, 'node_ajv2020': True, 'consumer_rejected': True},
                'python_dto': dto, 'python_jsonschema': json_schema, 'node_ajv2020': extra,
                'consumer_rejected': parser_rejected,
                'scope': 'Schema integer classifies the numeric value; the shared DTO is the authoritative typed import boundary.',
            }
        if identifier in consumer_hashes: details['consumer_sha256'] = consumer_hashes[identifier]
        cases.append({'case_id': identifier, 'status': 'PASS' if passed else 'FAIL', 'details': details})
    assert next(node, None) is None
    check.generation.write_json(evidence / 'cases.json', cases)
    return cases


def snapshot_entity_sum():
    from openbi.domain.semantics import validate_domain
    pack = json.loads((PRODUCT / 'samples/energy-demo/pack.yaml').read_text())
    contract = next(row for row in pack['contracts'] if row['metric_id'] == 'm_meter_end')
    ops = {row['dimension_id']: row['operators'] for row in contract['dimension_ops']}
    assert ops == {'d_site': ['sum'], 'd_day': ['period_end']}
    validate_domain('ContractRecord', contract)
    return {'metric_id': 'm_meter_end', 'entity_dimension': 'd_site', 'entity_operator': 'sum',
            'time_dimension': 'd_day', 'time_operator': 'period_end', 'accepted': True}


def snapshot_time_sum():
    from openbi.domain.semantics import ContractViolation, validate_domain
    pack = json.loads((PRODUCT / 'samples/energy-demo/pack.yaml').read_text())
    contract = next(row for row in pack['contracts'] if row['metric_id'] == 'm_meter_end')
    bad = deepcopy(contract)
    next(row for row in bad['dimension_ops'] if row['dimension_id'] == 'd_day')['operators'] = ['sum']
    query = json.loads((PRODUCT / 'contracts/examples/query_ir/valid.json').read_text())
    query.update(metric_id='m_meter_end', operator='sum')
    query['time'].update(start='2026-09-27', end='2026-09-30')
    outcomes = []
    for name, value, context in [('ContractRecord', bad, None), ('QueryIR', query, {'ContractRecord': contract})]:
        try: validate_domain(name, value, context)
        except ContractViolation as error:
            assert error.code == 'illegal_aggregation'
            outcomes.append({'type': name, 'code': error.code, 'rejected': True})
        else: raise AssertionError('snapshot time sum was accepted: ' + name)
    return {'counterexamples': outcomes, 'driver_query_calls': 0}


def case_functions():
    return {'contract.SEMANTIC.snapshot_entity_sum': snapshot_entity_sum,
            'contract.SEMANTIC.snapshot_time_sum': snapshot_time_sum}


import pytest


@pytest.mark.parametrize("case", list(case_functions().values()),
                         ids=[key.removeprefix("contract.") for key in case_functions()])
def test_contract_case(case):
    case()


def test_structural_vectors_across_runtimes(tmp_path):
    rows = run_cases(tmp_path)
    assert rows and all(row["status"] == "PASS" for row in rows), rows
