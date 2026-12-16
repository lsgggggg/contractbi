"""Independent stdlib hash oracle and registered contract domain case functions."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import struct
from typing import cast
import unittest

from openbi.domain.errors import ERROR_CODES, ErrorCode, action_exit, combine_statuses, http_status, wrapper_exit
from openbi.domain.hashing import (JSONObject, JSONValue, bytes_hash, canonical_json,
                                   content_hash, digest, files_digest, frame, pack_content_hash,
                                   parse_json, semantic_signature, source_content_hash, source_tables_content_hash)
from openbi.domain.references import registry, validate_graph
from openbi.domain.state_machine import TRANSITIONS, validate_dag, validate_job, validate_transition
from openbi.domain.versions import (capabilities, has_capability, validate_contract_version,
                                    validate_pins, validate_schema_version)

PRODUCT = Path(__file__).resolve().parents[3]


def independent_json(value: JSONValue) -> bytes:
    # A separately implemented oracle uses only stdlib JSON + escape-token rewrite.
    dumped = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    short = {'b': '0008', 'f': '000c', 'n': '000a', 'r': '000d', 't': '0009'}
    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        return '\\u' + short[token[1]] if token[1] in short else token
    return re.sub(r'\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})', replace, dumped).encode('utf-8')


def independent_digest(tag: str, parts: list[bytes]) -> str:
    values = [tag.encode('utf-8'), *parts]
    encoded = b''.join(struct.pack('>Q', len(value)) + value for value in values)
    return 'sha256:' + hashlib.sha256(encoded).hexdigest()


def _independent_object_hash(kind: str, value: JSONObject) -> str:
    projection = deepcopy({key: item for key, item in value.items() if key != 'content_hash'})
    if kind == 'policy_release':
        for rules_key in ('grants', 'denies'):
            for rule in cast(list[JSONObject], projection[rules_key]):
                for set_key in ('actions', 'metric_ids', 'column_ids'):
                    values = cast(list[str], rule[set_key])
                    assert len(values) == len(set(values))
                    rule[set_key] = cast(list[JSONValue], sorted(values))
    tag = 'openbi-' + kind.replace('_', '-') + '-v1'
    return independent_digest(tag, [independent_json(projection)])


def must_reject(action: Callable[[], object], code: str | None = None) -> None:
    try:
        action()
    except ValueError as error:
        if code is not None:
            assert code in str(error), (code, str(error))
    else:
        raise AssertionError('illegal input was accepted')


def _base(kind: str, identifier: str) -> JSONObject:
    return {'schema_version': f'openbi/{kind}/v1', 'object_id': identifier,
            'workspace_id': 'w_demo',
            'provenance': {'origin': 'synthetic', 'producer': 'manual', 'parents': []}}


def _aux(kind: str, identifier: str, payload: JSONObject) -> JSONObject:
    value: JSONObject = {'record_id': identifier, 'record_type': kind,
                         'workspace_id': 'w_demo', 'payload': payload}
    value['content_hash'] = _independent_object_hash(kind, value)
    return value


def synthetic_graph() -> list[JSONObject]:
    """A genuinely closed approved source/catalog/evidence/permission graph."""
    raw = b'Independent manual definition: used_kwh is a daily flow.\n'
    raw_hash = 'sha256:' + hashlib.sha256(raw).hexdigest()
    resource = _aux('resource_record', 'res_energy', {
        'resource_id': 'res_energy', 'workspace_id': 'w_demo', 'kind': 'duckdb',
        'canonical_path': '/synthetic/energy.duckdb', 'device_id': 'synthetic_device',
        'file_id': 'synthetic_file', 'content_hash': raw_hash, 'registered_by': 'owner1',
        'registered_at': '2026-09-30T16:00:00Z', 'read_only': True})
    connection = _base('connection_spec', 'conn1')
    connection.update({'kind': 'duckdb', 'location_ref': 'res_energy',
                       'scope': [{'table_id': 't_energy', 'column_ids': ['f_day', 'f_used']}],
                       'read_only': True, 'sample_limit': 0, 'egress': 'none'})
    schema: JSONObject = {'table_id': 't_energy', 'columns': [
        {'column_id': 'f_day', 'logical_type': 'date', 'nullable': False},
        {'column_id': 'f_used', 'logical_type': 'decimal', 'nullable': True}],
        'primary_key': ['f_day'], 'uniqueness': 'verified_full'}
    rows: list[JSONValue] = [{'f_day': '2026-09-30', 'f_used': '72.00'}]
    source_hash = independent_digest('openbi-source-v1', [independent_json(schema), independent_json(rows)])
    snapshot = _base('source_snapshot', 'snap1')
    snapshot.update({'connection_id': 'conn1', 'data_revision': 'data1',
                     'captured_at': '2026-09-30T16:00:00Z', 'content_hash': source_hash,
                     'tables': [{'table_id': 't_energy', 'physical_schema': 'main', 'physical_name': 'station_day',
                                 'columns': [{'column_id': 'f_day', 'physical_name': 'record_day',
                                              'logical_type': 'date', 'nullable': False},
                                             {'column_id': 'f_used', 'physical_name': 'used_kwh',
                                              'logical_type': 'decimal', 'nullable': True}],
                                 'primary_key': ['f_day'], 'row_count': 1, 'uniqueness': 'verified_full'}]})
    content = _aux('content_artifact', 'def_file', {'content_hash': raw_hash, 'media_type': 'text/plain'})
    evidence = _aux('evidence_record', 'ev1', {'evidence_id': 'ev1', 'kind': 'manual_confirmation',
                   'content_hash': raw_hash, 'scope': 'energy definition',
                   'observed_at': '2026-09-30T16:00:00Z', 'content_artifact_id': 'def_file',
                   'visibility': 'admin'})
    contract = _base('contract_record', 'c_used')
    contract.update({'metric_id': 'm_used', 'revision': 1, 'source_snapshot_id': 'snap1', 'family': 'flow',
                     'expression': {'kind': 'field', 'field': {'table_id': 't_energy', 'column_id': 'f_used'}},
                     'unit': 'kWh', 'grain': ['d_day'],
                     'dimension_ops': [{'dimension_id': 'd_day', 'operators': ['sum']}],
                     'time': {'dimension_id': 'd_day', 'rule': 'range_sum', 'timezone': 'Asia/Shanghai'},
                     'null_policy': 'propagate', 'empty_policy': 'null', 'confirmation': 'confirmed',
                     'evidence': [{'evidence_id': 'ev1', 'kind': 'manual_confirmation', 'content_hash': raw_hash,
                                   'scope': 'energy definition', 'observed_at': '2026-09-30T16:00:00Z'}],
                     'guarantee_status': 'none'})
    catalog = _base('catalog_release', 'cat1')
    catalog.update({'release_no': 1, 'source_snapshot_id': 'snap1', 'contract_ids': ['c_used'],
                    'metrics': [{'metric_id': 'm_used', 'contract_id': 'c_used', 'label': '用电量'}],
                    'dimensions': [{'dimension_id': 'd_day', 'field': {'table_id': 't_energy', 'column_id': 'f_day'},
                                    'label': '日期', 'entity_domain': None}], 'relations': [], 'status': 'published',
                    'approved_by': 'owner1', 'published_at': '2026-09-30T16:00:00Z'})
    catalog['content_hash'] = _independent_object_hash('catalog_release', catalog)
    policy = _base('policy_release', 'pol1')
    policy.update({'version': 1, 'default': 'deny', 'grants': [
        {'actor_id': 'owner1', 'actions': ['admin'], 'metric_ids': [], 'column_ids': [], 'row_filters': []},
        {'actor_id': 'owner1', 'actions': ['edit', 'query', 'read'], 'metric_ids': ['m_used'],
         'column_ids': ['f_day', 'f_used'], 'row_filters': []}], 'denies': [], 'synthetic_only': True})
    policy['content_hash'] = _independent_object_hash('policy_release', policy)
    return [resource, connection, snapshot, content, evidence, contract, catalog, policy]


def reference_case_graph(case: str) -> list[JSONObject]:
    graph = deepcopy(synthetic_graph())
    if case == 'dangling':
        graph[2]['connection_id'] = 'absent_connection'
    elif case == 'wrong_workspace':
        graph[0]['workspace_id'] = 'w_other'
        graph[0]['content_hash'] = _independent_object_hash('resource_record', graph[0])
    elif case == 'wrong_hash':
        evidence = cast(list[JSONObject], graph[5]['evidence'])
        evidence[0]['content_hash'] = 'sha256:' + '0' * 64
    elif case == 'wrong_kind':
        graph[2]['connection_id'] = 'cat1'
    elif case != 'closed_graph':
        raise ValueError('unknown reference case')
    return graph


def _check_reference(case: str) -> None:
    graph = reference_case_graph(case)
    if case == 'closed_graph':
        validate_graph(graph)
        frozen = json.loads((PRODUCT / 'contracts/references/registry.json').read_text())
        assert frozen == registry()
        # Source hash is independently grounded in logical schema/rows, not its envelope.
        schema: JSONObject = {'table_id': 't_energy', 'columns': [
            {'column_id': 'f_day', 'logical_type': 'date', 'nullable': False},
            {'column_id': 'f_used', 'logical_type': 'decimal', 'nullable': True}],
            'primary_key': ['f_day'], 'uniqueness': 'verified_full'}
        assert source_content_hash(schema, [{'f_day': '2026-09-30', 'f_used': '72.00'}]) == graph[2]['content_hash']
    else:
        must_reject(lambda: validate_graph(graph))


def _check_hash(vector_id: str) -> None:
    values = json.loads((PRODUCT / 'contracts/hashing/vectors.json').read_text())['vectors']
    vector = next(item for item in values if item['vector_id'] == vector_id)
    if vector.get('reject'):
        if 'raw_json' in vector:
            must_reject(lambda: parse_json(vector['raw_json']))
            if vector_id == 'float_rejected':
                for token in ('1.0', '1e2', 'NaN', 'Infinity', '-Infinity'):
                    must_reject(lambda token=token: parse_json(token))
                must_reject(lambda: canonical_json(cast(JSONValue, 1.0)))
            elif vector_id == 'duplicate_keys_rejected':
                must_reject(lambda: parse_json('{"nested":{"a":1,"a":2}}'))
                must_reject(lambda: canonical_json({'中文': 1}))
            elif vector_id == 'surrogate_rejected':
                must_reject(lambda: canonical_json('\udfff'))
        else:
            for file_set in vector['file_sets']:
                must_reject(lambda file_set=file_set: files_digest('tag', [(p, d.encode()) for p, d in file_set]))
            for name in ('/absolute', '../escape', 'a/../b', 'a\\b', 'a\x00b', 'C:drive', 'a//b'):
                must_reject(lambda name=name: files_digest('tag', [(name, b'x')]))
        return
    actual = []
    if 'file_sets' in vector:
        for index, file_set in enumerate(vector['file_sets']):
            parts: list[bytes] = []
            for path, data in sorted(file_set):
                parts.extend([path.encode(), data.encode()])
            expected = independent_digest('openbi-files-vector-v1', parts)
            assert expected == vector['expected'][index]['digest']
            result = files_digest('openbi-files-vector-v1', [(p, d.encode()) for p, d in file_set])
            assert result == expected
            actual.append(result)
        assert frame(b'abc') == b'\0\0\0\0\0\0\0\x03abc'
    else:
        for index, value in enumerate(vector['values']):
            kind = vector.get('kind')
            projection = {k: v for k, v in value.items() if k != 'content_hash'} if kind else value
            expected_bytes = independent_json(projection)
            assert expected_bytes.hex() == vector['expected'][index]['canonical_hex']
            assert canonical_json(projection) == expected_bytes
            tag = vector['expected'][index]['tag']
            expected = independent_digest(tag, [expected_bytes])
            assert vector['expected'][index]['digest'] == expected
            result = content_hash(kind, value) if kind else digest(tag, [canonical_json(value)])
            assert result == expected
            actual.append(result)
        if vector_id == 'newline_quote':
            all_controls = ''.join(chr(number) for number in range(32))
            assert canonical_json(all_controls) == independent_json(all_controls)
            assert b'\\n' not in canonical_json('\n')
    assert (actual[0] == actual[1]) == vector['equal']


def check_unknown_major() -> None:
    assert validate_schema_version('openbi/result_envelope/v1') == 'result_envelope'
    for value in ('openbi/result_envelope/v2', 'openbi/result_envelope/v0', 'old/result/v1',
                  'openbi/no_such/v1', 'openbi/content_artifact/v1'):
        must_reject(lambda value=value: validate_schema_version(value), 'unsupported_schema_version')
    for version in ('2.0.0', '1.0.1', '1.1.0', '1.0', '01.0.0'):
        must_reject(lambda version=version: validate_contract_version(version))


def check_legal_edges() -> None:
    for source, targets in TRANSITIONS.items():
        for target in targets:
            validate_transition(source, target)
    assert validate_transition('created', 'interrupted') is None


def check_illegal_edges() -> None:
    for source, targets in TRANSITIONS.items():
        for target in TRANSITIONS:
            if target not in targets:
                must_reject(lambda source=source, target=target: validate_transition(source, target))
    empty: JSONObject = {'plan_id': None, 'result_ids': [], 'fact_set_id': None,
                         'document_id': None, 'version_id': None, 'run_binding_id': None}
    for state in ('completed', 'failed', 'cancelled', 'interrupted'):
        must_reject(lambda state=state: validate_transition(state, 'running'))
    job: JSONObject = {'state': 'completed', 'outcome': 'denied', 'output_mode': 'both', 'outputs': empty}
    validate_job(job)
    bad = deepcopy(job)
    cast(JSONObject, bad['outputs'])['version_id'] = 'ver1'
    must_reject(lambda: validate_job(bad))


def check_dag() -> None:
    validate_dag(['q1', 'q2', 'q3'], [('q1', 'q2'), ('q2', 'q3')])
    for edges in ([('q1', 'q1')], [('q1', 'q2'), ('q2', 'q1')], [('q1', 'missing')]):
        must_reject(lambda edges=edges: validate_dag(['q1', 'q2'], edges))


def check_capabilities() -> None:
    from openbi.domain.contracts.common import ErrorCode as GeneratedErrorCode
    assert ErrorCode is GeneratedErrorCode
    for operator in ('sum', 'count', 'period_end'):
        assert has_capability('operator', operator)
    for operator in ('ratio_of_sums', 'weighted_mean', 'distinct_count'):
        assert not has_capability('operator', operator)
    assert has_capability('dialect', 'duckdb')
    assert not has_capability('dialect', 'mysql')
    must_reject(lambda: has_capability('unknown', 'sum'))
    caps = capabilities()
    assert caps['max_metrics'] == 1 and caps['max_dimensions'] == 2
    assert caps['query_result_cache'] is False
    validate_pins({'source_snapshot_id': 'snap1', 'catalog_release_id': 'cat1', 'policy_version': 1,
                   'compiler_version': '0.1.0', 'contract_schema_version': '1.0.0', 'renderer_version': '0.1.0'})
    assert len(ERROR_CODES) == 36 and 'config_conflict' in ERROR_CODES
    for code in ERROR_CODES:
        assert http_status(cast(ErrorCode, code)) in (403, 404, 409, 422, 502, 503, 504)
    assert http_status('access_denied', cross_workspace=True) == 404
    assert http_status('access_denied') == 403
    assert http_status('version_conflict') == 409 and http_status('invalid_contract') == 422
    assert wrapper_exit(combine_statuses(['PENDING_ENV', 'FAIL'])) == 1
    assert wrapper_exit(combine_statuses(['PARTIAL', 'PENDING_ENV'])) == 3
    assert combine_statuses([]) == 'PARTIAL'
    assert action_exit('missing_prerequisite') == 2


def check_projection_invariants() -> None:
    """Additional source/pack/signature checks grouped with frozen hash cases."""
    schema: JSONObject = {'table_id': 't1', 'columns': [
        {'column_id': 'f1', 'logical_type': 'integer', 'nullable': False},
        {'column_id': 'f2', 'logical_type': 'decimal', 'nullable': True}],
        'primary_key': ['f1'], 'uniqueness': 'verified_full'}
    rows: list[JSONObject] = [{'f1': 10, 'f2': '2.00'}, {'f1': 2, 'f2': None}]
    expected = independent_digest('openbi-source-v1', [independent_json(schema), independent_json(rows[::-1])])
    assert source_content_hash(schema, rows) == expected == source_content_hash(schema, rows[::-1])
    assert source_tables_content_hash([(schema, rows)]) == expected
    second = deepcopy(schema)
    second['table_id'] = 't2'
    expected_multi = independent_digest('openbi-source-v1', [independent_json(schema), independent_json(rows[::-1]),
                                                            independent_json(second), independent_json(rows[::-1])])
    assert source_tables_content_hash([(second, rows), (schema, rows)]) == expected_multi
    must_reject(lambda: source_tables_content_hash([(schema, rows), (schema, rows)]))
    must_reject(lambda: digest('openbi-source-v1', [b'only schema']))
    must_reject(lambda: source_content_hash(schema, [rows[0], rows[0]]))
    bad_schema = dict(schema)
    bad_schema['captured_at'] = '2026-10-01T00:00:00Z'
    must_reject(lambda: source_content_hash(bad_schema, rows))
    decimal_key_schema = deepcopy(schema)
    decimal_key_schema['primary_key'] = ['f2']
    decimal_rows: list[JSONObject] = [{'f1': 1, 'f2': '10.00'}, {'f1': 2, 'f2': '2.00'}]
    expected_decimal_key = independent_digest('openbi-source-v1', [independent_json(decimal_key_schema),
                                                                 independent_json(decimal_rows[::-1])])
    assert source_content_hash(decimal_key_schema, decimal_rows) == expected_decimal_key
    must_reject(lambda: source_content_hash(schema, [{'f1': 1, 'f2': '1e3'}]))
    files = [('data.csv', b'id,value\n1,2.00\n')]
    manifest: JSONObject = {'content_hash': 'ignored', 'generated_at': 'now', 'seed': 1,
                             'reference_clock': '2026-10-01T00:00:00Z',
                             'files': [{'relative_path': 'data.csv', 'sha256': hashlib.sha256(files[0][1]).hexdigest()}]}
    projection = {k: v for k, v in manifest.items() if k not in ('content_hash', 'generated_at')}
    expected_pack = independent_digest('openbi-pack-content-v1', [independent_json(projection), b'data.csv', files[0][1]])
    assert pack_content_hash(manifest, files) == expected_pack
    changed = dict(manifest)
    changed['generated_at'] = 'later'
    assert pack_content_hash(changed, files) == expected_pack
    must_reject(lambda: pack_content_hash(manifest, [('data.csv', b'wrong')]))
    graph = synthetic_graph()
    contract = graph[5]
    dimensions = cast(list[JSONObject], graph[6]['dimensions'])
    field_types = {'t_energy.f_used': 'decimal', 't_energy.f_day': 'date'}
    signature = semantic_signature([contract], dimensions, {'d_day': None}, field_types)
    changed_contract = deepcopy(contract)
    changed_contract['object_id'] = 'c_new'
    changed_contract['source_snapshot_id'] = 'snap_new'
    changed_contract['evidence'] = []
    assert semantic_signature([changed_contract], dimensions, {'d_day': None}, field_types) == signature
    changed_contract['unit'] = 'MWh'
    assert semantic_signature([changed_contract], dimensions, {'d_day': None}, field_types) != signature
    assert semantic_signature([contract], dimensions, {'d_day': ['2026-09-30']}, field_types) != signature
    policy = deepcopy(graph[7])
    grants = cast(list[JSONObject], policy['grants'])
    grants[1]['actions'] = ['read', 'query', 'edit']
    grants[1]['column_ids'] = ['f_used', 'f_day']
    assert content_hash('policy_release', policy) == graph[7]['content_hash']
    grants[1]['column_ids'] = ['f_used', 'f_used']
    must_reject(lambda: content_hash('policy_release', policy))


def check_full_graph() -> None:
    """Extra registered case: 20 root types + real byte/row provenance + aux DTOs.

    It intentionally has its own case ID in the parent G0 manifest; it does not
    silently enlarge the old REF.closed_graph denominator.
    """
    import sys
    if str(PRODUCT) not in sys.path:
        sys.path.insert(0, str(PRODUCT))
    from contracts.models.registry import ROOT_NAMES, TYPES
    from contracts.models.roots import Widget
    from openbi.domain.hashing import ROOT_KINDS, normalize_kind
    from openbi.domain.references import _validate_widget
    directory = PRODUCT / 'contracts/references/graphs'
    graph = cast(list[JSONObject], parse_json((directory / 'full_graph.json').read_bytes()))
    grounding = cast(JSONObject, parse_json((directory / 'full_graph-grounding.json').read_bytes()))
    roots = {cast(str, obj['schema_version']).split('/')[1] for obj in graph if 'schema_version' in obj}
    assert roots == ROOT_KINDS and len(roots) == 20
    root_names = {normalize_kind(name): name for name in ROOT_NAMES}
    wrappers = [obj for obj in graph if 'record_type' in obj]
    assert len(wrappers) == 11
    for obj in graph:
        if 'schema_version' in obj:
            kind = cast(str, obj['schema_version']).split('/')[1]
            name = root_names[kind]
        else:
            kind = cast(str, obj['record_type'])
            name = 'ArtifactRecord'
        TYPES[name].validate_python(obj)
        if 'record_type' in obj or kind in ('catalog_release', 'policy_release', 'document_version'):
            assert obj['content_hash'] == _independent_object_hash(kind, obj)
        if kind == 'catalog_draft':
            payload = cast(JSONObject, obj['payload'])
            assert payload['content_hash'] == _independent_object_hash(kind, payload)
    validate_graph(graph)
    by_id = {cast(str, obj.get('object_id', obj.get('record_id'))): obj for obj in graph}
    literal_rows: list[JSONObject] = [
        {'f_site': 'A', 'f_day': '2026-09-27', 'f_used': '11.00', 'f_meter': '105.00'},
        {'f_site': 'A', 'f_day': '2026-09-28', 'f_used': '0.00', 'f_meter': '110.00'},
        {'f_site': 'A', 'f_day': '2026-09-29', 'f_used': '13.00', 'f_meter': '115.00'},
        {'f_site': 'A', 'f_day': '2026-09-30', 'f_used': '14.00', 'f_meter': '120.00'},
        {'f_site': 'B', 'f_day': '2026-09-27', 'f_used': '21.00', 'f_meter': '205.00'},
        {'f_site': 'B', 'f_day': '2026-09-28', 'f_used': '22.00', 'f_meter': '210.00'},
        {'f_site': 'B', 'f_day': '2026-09-29', 'f_used': '23.00', 'f_meter': '215.00'},
        {'f_site': 'B', 'f_day': '2026-09-30', 'f_used': '24.00', 'f_meter': '220.00'},
        {'f_site': 'C', 'f_day': '2026-09-27', 'f_used': '31.00', 'f_meter': '305.00'},
        {'f_site': 'C', 'f_day': '2026-09-28', 'f_used': '32.00', 'f_meter': '310.00'},
        {'f_site': 'C', 'f_day': '2026-09-29', 'f_used': None, 'f_meter': '315.00'},
        {'f_site': 'C', 'f_day': '2026-09-30', 'f_used': '34.00', 'f_meter': '320.00'},
    ]
    assert grounding['rows'] == literal_rows
    literal_csv = (b'station_code,record_day,used_kwh,meter_kwh\n'
                   b'A,2026-09-27,11.00,105.00\nA,2026-09-28,0.00,110.00\n'
                   b'A,2026-09-29,13.00,115.00\nA,2026-09-30,14.00,120.00\n'
                   b'B,2026-09-27,21.00,205.00\nB,2026-09-28,22.00,210.00\n'
                   b'B,2026-09-29,23.00,215.00\nB,2026-09-30,24.00,220.00\n'
                   b'C,2026-09-27,31.00,305.00\nC,2026-09-28,32.00,310.00\n'
                   b'C,2026-09-29,,315.00\nC,2026-09-30,34.00,320.00\n')
    assert (directory / 'full_graph-station_day.csv').read_bytes() == literal_csv
    schema = deepcopy(cast(JSONObject, grounding['schema']))
    columns = cast(list[JSONObject], schema['columns'])
    schema['columns'] = sorted(columns, key=lambda col: cast(str, col['column_id']))
    expected_source = independent_digest('openbi-source-v1', [independent_json(schema), independent_json(literal_rows)])
    assert expected_source == by_id['snap1']['content_hash'] == grounding['source_content_hash']
    assert source_content_hash(cast(JSONObject, grounding['schema']), literal_rows) == expected_source
    for raw in cast(list[JSONObject], grounding['raw_contents']):
        filename = cast(str, raw['file'])
        assert '/' not in filename and '..' not in filename
        content = (directory / filename).read_bytes()
        expected_raw = 'sha256:' + hashlib.sha256(content).hexdigest()
        payload = cast(JSONObject, by_id[cast(str, raw['artifact_id'])]['payload'])
        assert expected_raw == raw['content_hash'] == payload['content_hash']
    contract = by_id['c_used']
    dimensions = cast(list[JSONObject], by_id['cat1']['dimensions'])
    semantic_expected: JSONObject = {
        'metrics': {'m_used': {'family': 'flow', 'expression': {'kind': 'field', 'logical_type': 'decimal'},
                             'unit': 'kWh', 'grain': ['d_site', 'd_day'],
                             'dimension_ops': [{'dimension_id': 'd_site', 'operators': ['sum']},
                                               {'dimension_id': 'd_day', 'operators': ['sum']}],
                             'time': {'dimension_id': 'd_day', 'rule': 'range_sum', 'timezone': 'Asia/Shanghai'},
                             'null_policy': 'propagate', 'empty_policy': 'null'}},
        'dimensions': {'d_site': {'logical_type': 'string', 'entity_domain': ['A', 'B', 'C']},
                       'd_day': {'logical_type': 'date', 'entity_domain': None}},
        'authorized_coverage': {'d_site': ['A', 'B', 'C'], 'd_day': None},
    }
    expected_signature = independent_digest('openbi-semantic-signature-v1', [independent_json(semantic_expected)])
    recipe = cast(JSONObject, by_id['recipe1']['payload'])
    assert recipe['semantic_signature'] == expected_signature
    assert semantic_signature([contract], dimensions, cast(JSONObject, grounding['authorized_coverage']),
                              cast(dict[str, str], grounding['field_types'])) == expected_signature
    assert by_id['result1']['rows'] == [['72.00']]
    assert cast(list[JSONObject], by_id['facts1']['facts'])[0]['value'] == '72.00'
    binding = cast(JSONObject, by_id['binding1']['payload'])
    assert cast(list[JSONObject], binding['entries'])[0]['data_revision'] == by_id['snap1']['data_revision']
    # DTO validation precedes the isolated widget semantic rule, as in production.
    line = deepcopy(cast(list[JSONObject], by_id['dash1']['widgets'])[0])
    line['type'] = 'line'
    line['bindings'] = [{'role': 'x', 'field_id': 'time'}, {'role': 'y', 'field_id': 'value'}]
    Widget.model_validate(line)
    line_result = deepcopy(by_id['result1'])
    line_result['columns'] = [
        {'field_id': 'time', 'label': 'Time', 'logical_type': 'datetime', 'nullable': True, 'unit': None},
        {'field_id': 'value', 'label': 'Value', 'logical_type': 'decimal', 'nullable': False, 'unit': 'kWh'},
    ]
    line_result['row_count'] = 2
    line_result['rows'] = [['2026-01-01T00:00:00Z', '1.00'], ['2026-01-01T00:00:00.1Z', '2.00']]
    TYPES['ResultEnvelope'].validate_python(line_result)
    _validate_widget(line, line_result)
    line_result['rows'] = [['2026-01-01T00:00:00.0000001Z', '1.00'],
                           ['2026-01-01T00:00:00.0000002Z', '2.00']]
    TYPES['ResultEnvelope'].validate_python(line_result)
    _validate_widget(line, line_result)
    for x_values in (['2026-01-01T00:00:00.1Z', '2026-01-01T00:00:00Z'],
                     ['2026-01-01T00:00:00.0000002Z', '2026-01-01T00:00:00.0000001Z'],
                     ['2026-01-01T00:00:00Z', '2026-01-01T00:00:00.0Z'],
                     [None, '2026-01-01T00:00:00.1Z']):
        line_result['rows'] = [[x_values[0], '1.00'], [x_values[1], '2.00']]
        TYPES['ResultEnvelope'].validate_python(line_result)
        must_reject(lambda: _validate_widget(line, line_result))
    cast(list[JSONObject], line_result['columns'])[0]['logical_type'] = 'date'
    line_result['rows'] = [['2026-01-01', '1.00'], ['2026-01-02', '2.00']]
    TYPES['ResultEnvelope'].validate_python(line_result)
    _validate_widget(line, line_result)
    # Negative controls are genuine mutations of the full graph, not pre-filled statuses.
    tampered = deepcopy(graph)
    result = next(obj for obj in tampered if obj.get('object_id') == 'result1')
    result['rows'] = [['73.00']]
    must_reject(lambda: validate_graph(tampered), 'invalid_bindings')
    tampered = deepcopy(graph)
    binding_obj = next(obj for obj in tampered if obj.get('record_type') == 'run_binding')
    payload = cast(JSONObject, binding_obj['payload'])
    cast(list[JSONObject], payload['entries'])[0]['document_query_id'] = 'different_query'
    binding_obj['content_hash'] = content_hash('run_binding', binding_obj)
    must_reject(lambda: validate_graph(tampered))
    tampered = deepcopy(graph)
    document = next(obj for obj in tampered if obj.get('object_id') == 'dash1')
    version = next(obj for obj in tampered if obj.get('object_id') == 'ver1')
    cast(list[JSONObject], document['widgets'])[0]['bindings'] = [{'role': 'value', 'field_id': 'absent_field'}]
    version['document_snapshot'] = deepcopy(document)
    version['content_hash'] = content_hash('document_version', version)
    must_reject(lambda: validate_graph(tampered), 'invalid_bindings')
    tampered = deepcopy(graph)
    version = next(obj for obj in tampered if obj.get('object_id') == 'ver1')
    cast(JSONObject, version['document_snapshot'])['workspace_id'] = 'w_other'
    version['content_hash'] = content_hash('document_version', version)
    must_reject(lambda: validate_graph(tampered), 'workspace')


def case_functions() -> dict[str, Callable[[], None]]:
    cases: dict[str, Callable[[], None]] = {
        'contract.U05': check_unknown_major, 'contract.U06': check_legal_edges,
        'contract.U07': check_illegal_edges, 'contract.U08': lambda: _check_reference('dangling'),
        'contract.U09': check_dag, 'contract.U10': check_capabilities,
    }
    for identifier in ('key_order', 'array_order', 'unicode_combining', 'newline_quote', 'integer_vs_string',
                       'file_frame_boundary', 'excluded_top_level', 'nested_hash', 'float_rejected',
                       'duplicate_keys_rejected', 'surrogate_rejected', 'unsafe_integer_rejected',
                       'file_path_conflict_rejected'):
        def function(identifier: str = identifier) -> None:
            _check_hash(identifier)
            if identifier == 'excluded_top_level':
                check_projection_invariants()
        cases['contract.HASH.' + identifier] = function
    for identifier in ('closed_graph', 'dangling', 'wrong_workspace', 'wrong_hash', 'wrong_kind'):
        cases['contract.REF.' + identifier] = lambda identifier=identifier: _check_reference(identifier)
    return cases


def run_cases() -> list[JSONObject]:
    outcomes: list[JSONObject] = []
    for identifier, function in case_functions().items():
        try:
            function()
            status, details = 'PASS', 'registered independent assertions completed'
        except Exception as error:
            status, details = 'FAIL', type(error).__name__ + ': ' + str(error)
        outcomes.append({'case_id': identifier, 'owner': 'contract', 'phase': 'g0',
                         'status': status, 'details': details})
    return outcomes


class DomainCases(unittest.TestCase):
    def test_registered_cases(self) -> None:
        for identifier, function in case_functions().items():
            with self.subTest(case_id=identifier):
                function()

    def test_full_graph(self) -> None:
        check_full_graph()


if __name__ == '__main__':
    unittest.main()


import pytest


@pytest.mark.parametrize("case", list(case_functions().values()),
                         ids=[key.removeprefix("contract.") for key in case_functions()])
def test_contract_case(case):
    case()
