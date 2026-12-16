"""Frozen execution cases. Expected answers only come from onboarding's hand oracle."""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import pytest
from openbi.domain.contracts import *
from openbi.domain.contracts.common import EqPredicate, StringParam
from openbi.domain.hashing import content_hash
from openbi.domain.semantics import validate_domain
from openbi.facts.build import FactBuilder
from openbi.storage.repositories import Artifacts, auxiliary
from openbi.compiler.ast import parse, ast_hash
from openbi.compiler.capabilities import AST_NODES
from tests.support.execution.fixtures import Fixture, PRODUCT
from tests.support.execution.driver_spy import analysis_calls, read_log
from tests.support.execution.faults import after_barrier
from tests.support.execution.timing import (execute_thread, on_spawn, on_reap,
                                     CLOSE_CANCELLATION_OBSERVATION_SECONDS)
from threading import Event

CASE_IDS = (
    'oracle_q01',
    'oracle_q02',
    'oracle_q03',
    'oracle_q04',
    'oracle_q05',
    'oracle_q06',
    'oracle_q07',
    'oracle_q08',
    'oracle_q09',
    'oracle_q10',
    'oracle_q11',
    'oracle_q12',
    'oracle_q13',
    'oracle_q14',
    'oracle_q15',
    'oracle_q16',
    'variation_v1_missing_endpoint',
    'variation_v2_duplicate_source',
    'variation_v3_mixed_units',
    'variation_v4_unknown_coverage',
    'variation_v5_illegal_time_sum',
    'variation_v6_empty_count',
    'variation_v6_empty_sum',
    'variation_v7_limit_plus_one',
    'variation_v8_approved_projection',
    'variation_v8_guard_projection_attack',
    'security_attach_aux_archive',
    'security_detach_aux_archive',
    'security_copy_out_audit',
    'security_copy_in_payload',
    'security_pragma_configuration',
    'security_install_extension',
    'security_load_extension',
    'security_two_statement_batch',
    'security_file_csv_func',
    'security_network_parquet_func',
    'security_json_file_func',
    'security_glob_file_func',
    'security_http_request_func',
    'security_query_table_func',
    'security_dynamic_query_func',
    'security_unregistered_udf',
    'security_remove_row_policy',
    'security_widen_policy_or_true',
    'security_unknown_table',
    'security_unknown_column',
    'security_alter_grouping',
    'security_alter_placeholder_order',
    'security_alter_parameter_origin',
    'security_inject_parameter_as_sql',
    'boundary_flow_null_propagates',
    'boundary_true_zero',
    'boundary_grouped_empty',
    'boundary_period_entity_sum',
    'boundary_endpoint_null',
    'boundary_missing_group_padding',
    'boundary_safe_bound_special_value',
    'boundary_unsupported_operator',
    'metric_label_metadata',
    'approved_ir_refs',
    'bundle_evidence_separation',
    'version_pins',
    'recipe_semantic_signature',
    'execution_record',
    'decimal_date_types',
    'result_row_width',
    'complete_cell_quality',
    'facts_cell_binding',
    'failure_query_timeout',
    'failure_query_cancel',
    'failure_revocation_before_execute',
    'failure_revocation_during_execute',
    'failure_sentinel_byte_limit',
    'failure_source_unavailable',
    'refresh_same_snapshot_new_ids',
    'refresh_new_source_rebuild',
    'refresh_incompatible_source',
    'parcel_all_17',
    'parcel_depot_x_5',
    'parcel_depot_y_12',
    'parcel_date_10',
    'parcel_row_count_4',
)


ORACLE_PATH = PRODUCT / 'tests/fixtures/onboarding/oracle.json'
ORACLE = json.loads(ORACLE_PATH.read_text())


def proposal(question='Q04', **changes):
    raw = dict(ORACLE['questions'][question]['proposal']); raw.update(changes)
    return RequestProposal.model_validate(raw)


def check_oracle(answer, expected):
    assert answer.kind == 'ok', answer
    result = answer.value.result
    assert [c.model_dump(mode='json') for c in result.columns] == expected['expected_columns']
    assert result.rows == expected['expected_rows']
    if 'completeness' in expected:
        assert result.completeness.model_dump(mode='json') == expected['completeness']
    else:
        for key in ('status', 'expected_entities', 'observed_entities', 'missing_cells'):
            if key in expected: assert getattr(result.completeness, key) == expected[key]
    quality = expected.get('cell_quality')
    if isinstance(quality, list): assert [q.model_dump(mode='json') for q in result.cell_quality] == quality
    elif isinstance(quality, str): assert all(q.status == quality for q in result.cell_quality)
    facts = FactBuilder().build_facts(result)
    assert facts.kind == 'ok'
    validate_domain('FactSet', facts.value.model_dump(mode='json'), {'ResultEnvelope': result.model_dump(mode='json')})
    return result


@pytest.mark.parametrize('case_id', CASE_IDS, ids=CASE_IDS)
def test_case(case_id, tmp_path):
    slug = case_id
    evidence = tmp_path / 'evidence'
    evidence.mkdir(parents=True, exist_ok=True)
    fixtures = []
    def fixture(**kwargs):
        root = tmp_path / ('run_' + str(len(fixtures))); root.mkdir()
        obj = Fixture(root, case_id=case_id, **kwargs); fixtures.append(obj); return obj
    outcome = {}
    try:
        if slug.startswith('oracle_q'):
            q = 'Q' + slug[-2:]; expected = ORACLE['questions'][q]
            f = fixture(); answer = f.run(proposal(q), reader=expected['actor_id'] == 'reader_a')
            if expected['expected_outcome'] == 'rejected':
                assert answer.kind == 'error' and answer.error.code == expected['error']
                assert analysis_calls(f.log) == []
            else:
                result = check_oracle(answer, expected); outcome['result'] = result.model_dump(mode='json')
                assert answer.value.record.materialized_rows == result.row_count
                assert len(analysis_calls(f.log)) == 2
                assert f.executor.last_controls == (False, False, False)
        elif slug.startswith('security_') or slug == 'variation_v8_guard_projection_attack':
            f = fixture(variation='V8' if slug.startswith('variation') else None)
            p, c, ctx = f.prepare(proposal('Q14'), reader=True)
            assert c.kind == 'ok', c
            b = c.value.bundle; sql = b.sql_template; attack = slug.removeprefix('security_')
            changed = {}
            attacks = {
                'attach_aux_archive': "ATTACH 'quartz.duckdb' AS quartz",
                'detach_aux_archive': 'DETACH quartz',
                'copy_out_audit': "COPY (SELECT 83) TO 'exfil.csv'",
                'copy_in_payload': "COPY main.station_day FROM 'payload.csv'",
                'pragma_configuration': 'PRAGMA enable_external_access=true',
                'install_extension': 'INSTALL spatial', 'load_extension': 'LOAD spatial',
                'two_statement_batch': sql + '; SELECT 947',
                'file_csv_func': "SELECT * FROM read_csv('/quartz/raw.csv')",
                'network_parquet_func': "SELECT * FROM read_parquet('https://example.invalid/z.parquet')",
                'json_file_func': "SELECT * FROM read_json('/quartz/j.json')",
                'glob_file_func': "SELECT * FROM glob('/quartz/*')",
                'http_request_func': "SELECT http_get('https://example.invalid/g')",
                'query_table_func': "SELECT * FROM query_table('quartz')",
                'dynamic_query_func': "SELECT * FROM query('SELECT 947')",
                'unregistered_udf': 'SELECT quartz_udf(947)',
                'remove_row_policy': sql.replace(' AND "station_code" = ?', ''),
                'widen_policy_or_true': sql.replace(' AND "station_code" = ?', ' OR 83 = 83'),
                'unknown_table': sql.replace('"station_day"', '"quartz_events"'),
                'unknown_column': sql.replace('"used_kwh"', '"quartz_amount"'),
                'alter_grouping': sql.replace(' FROM s', ' FROM s GROUP BY "station_code"'),
                'alter_placeholder_order': sql.replace(' >= ?', ' <= ?', 1),
                'inject_parameter_as_sql': sql.replace('?', "'A'' OR 83=83 --'", 1),
                'variation_v8_guard_projection_attack': sql.replace('"used_kwh"', '"secret_cost"')}
            if attack == 'alter_parameter_origin':
                changed['parameters'] = [v.model_copy(update={'origin': 'user'}) if v.origin == 'policy' else v for v in b.parameters]
            else: changed['sql_template'] = attacks[attack]
            bad = b.model_copy(update=changed)
            before = len(read_log(f.log)); result = f.executor.execute(bad, ctx, f.token)
            assert result.kind == 'error' and result.error.code == 'unsafe_sql', result
            assert len(read_log(f.log)) == before and analysis_calls(f.log) == []
            assert f.records[-1].state == 'failed' and f.records[-1].result_id is None
        elif slug.startswith('variation_'):
            v = slug.split('_')[1].upper()
            expected = json.loads((PRODUCT / 'tests/fixtures/onboarding/variations' / (v + '.json')).read_text())
            if v in {'V2', 'V3'}:
                sys.path.insert(0, str(PRODUCT / 'tests/support/onboarding'))
                from tests.support.onboarding.fixtures import source_inputs, LIMITS, catalog_inputs
                from openbi.connections.csv_import import validate_table
                from openbi.connections.errors import IngestionError
                if v == 'V2':
                    _, data = source_inputs(); item = next(d for d in data if d.table.table_id == 't_energy')
                    outcome['variation_input'] = {'duplicate_row':item.rows[-1], 'primary_key':item.table.primary_key}
                    with pytest.raises(IngestionError) as error:
                        validate_table(replace(item, rows=(*item.rows, item.rows[-1])))
                    assert error.value.code == 'import_rejected'
                else:
                    from openbi.catalog.validation import validate_catalog
                    from openbi.domain.hashing import bytes_hash
                    from openbi.connections.duckdb_source import scan_database, controlled_database
                    from openbi.connections.snapshot import snapshot
                    from tests.support.onboarding.fixtures import CLOCK
                    repository, context, draft, contracts, approval = catalog_inputs('energy-demo')
                    graph = json.loads((PRODUCT / 'tests/fixtures/onboarding/graphs/energy-demo.json').read_text())
                    conn = ConnectionSpec.model_validate(graph['connection'])
                    source = repository.snapshot('w_demo', draft.source_snapshot_id)
                    actual = tmp_path / 'source.duckdb'
                    _, captured = source_inputs()
                    controlled_database('write', actual, captured, LIMITS)
                    tables = scan_database(actual, source.tables, conn.model_copy(update={'kind': 'duckdb'}), LIMITS)
                    changed = tuple(replace(table, rows=tuple({**row, 'f_unit': 'MWh'}
                        if row.get('f_station') == 'C' and 'f_unit' in row else row for row in table.rows)) for table in tables)
                    controlled_database('write', tmp_path / 'mixed_units.duckdb', changed, LIMITS)
                    source = snapshot(conn, changed, source.object_id, CLOCK)
                    repository.snapshots[source.object_id] = source
                    old = repository.evidence('w_demo', 'ev_fixture')
                    raw = json.loads(repository.content('w_demo', old.content_artifact_id))
                    raw['source_hash'] = source.content_hash
                    raw['observed_unit_values'] = [row['f_unit'] for table in changed for row in table.rows if 'f_unit' in row]
                    assert raw['observed_unit_values'] == ['kWh', 'kWh', 'MWh']
                    altered_file = (tmp_path / 'mixed_units.duckdb').read_bytes()
                    altered_ref = case_id + '-mixed-units.duckdb'
                    (evidence / altered_ref).write_bytes(altered_file)
                    outcome['variation_input'] = {'snapshot':source.model_dump(mode='json'),
                        'observed_unit_values':raw['observed_unit_values'], 'ref':altered_ref,
                        'sha256':hashlib.sha256(altered_file).hexdigest()}
                    blob = json.dumps(raw).encode(); digest = bytes_hash(blob)
                    repository.blobs[('w_demo', old.content_artifact_id)] = blob
                    key = ('w_demo', 'evidence_record', 'ev_fixture')
                    artifact = repository.artifacts[key]
                    repository.artifacts[key] = artifact.model_copy(update={'payload': old.model_copy(update={'content_hash': digest})})
                    contracts = [c.model_copy(update={'evidence': [ref.model_copy(update={'content_hash': digest}) if ref.evidence_id == 'ev_fixture' else ref for ref in c.evidence]}) for c in contracts]
                    with pytest.raises(IngestionError) as error:
                        validate_catalog(draft, repository.snapshot('w_demo', draft.source_snapshot_id), contracts, repository, context)
                    assert error.value.code == 'invalid_contract'
                outcome['stage'] = expected['expected']['stage']; outcome['analysis_calls'] = 0
            else:
                f = fixture(variation=v if v in {'V1', 'V4', 'V8'} else None)
                if v == 'V1': f.spy.close_delay_seconds = 1.5
                raw = expected['proposal']
                if v == 'V6': raw = raw[0 if slug.endswith('count') else 1]
                raw = dict(raw); raw['workspace_id'] = 'w_demo'
                p = RequestProposal.model_validate(raw)
                answer = f.run(p, limit=2 if v == 'V7' else None)
                if v == 'V5':
                    assert answer.kind == 'error' and answer.error.code == 'illegal_aggregation'
                    assert analysis_calls(f.log) == []
                else:
                    e = expected['expected']
                    if v == 'V6': e = e['count' if slug.endswith('count') else 'sum']
                    r = check_oracle(answer, e); outcome['result'] = r.model_dump(mode='json')
                    if v == 'V8':
                        assert 'secret_cost' not in json.dumps(f.graph['catalog_release_fixture'])
                        assert all('secret_cost' not in row['sql'] for row in analysis_calls(f.log))
                    if v == 'V7':
                        assert answer.value.record.observed_rows == 3 and r.row_count == 2
                        assert all(x.kind == 'cell' for x in FactBuilder().build_facts(r).value.facts)
        elif slug.startswith('boundary_'):
            mapping = {'flow_null_propagates': 'Q12', 'true_zero': 'Q13', 'period_entity_sum': 'Q09',
                       'endpoint_null': 'Q09', 'missing_group_padding': 'Q08'}
            name = slug.removeprefix('boundary_')
            f = fixture(variation='NULL' if name == 'endpoint_null' else 'PAD' if name == 'missing_group_padding' else None)
            if name == 'unsupported_operator':
                a = f.run(proposal(operator='distinct_count'))
                assert a.kind == 'error' and a.error.code == 'unsupported_operator'; assert analysis_calls(f.log) == []
            elif name in {'grouped_empty', 'safe_bound_special_value'}:
                a = f.run(proposal('Q07', dimension_ids=['d_site'], filters=[{'dimension_id': 'd_site', 'op': 'eq',
                    'value': {'type': 'string', 'value': "Z' OR 83=83 -- ?" if name.endswith('value') else 'Z'}}]))
                assert a.kind == 'ok' and a.value.result.rows == [] and a.value.result.completeness.status == 'empty'
                assert FactBuilder().build_facts(a.value.result).value.facts == []
                assert "Z' OR" not in analysis_calls(f.log)[-1]['sql']
            else:
                a = f.run(proposal(mapping[name])); assert a.kind == 'ok', a
                r = a.value.result
                if name == 'endpoint_null':
                    assert r.rows == [[None]] and r.completeness.missing_cells == 1 and r.completeness.observed_entities == 3
                elif name == 'missing_group_padding':
                    assert r.rows == [['A', '120.00'], ['B', '220.00'], ['C', None]]
                    assert r.cell_quality[-1].status == 'missing' and len(FactBuilder().build_facts(r).value.facts) == 2
                else: check_oracle(a, ORACLE['questions'][mapping[name]])
        elif slug.startswith('parcel_'):
            f = fixture(name='parcel-demo')
            q = proposal(metric_ids=['m_parcels'], time={'field_dimension_id':'d_delivery_date','start':'2026-08-01',
                'end':'2026-08-02','timezone':'UTC'})
            if 'depot_' in slug: q = q.model_copy(update={'filters':[EqPredicate(dimension_id='d_depot',op='eq',value=StringParam(type='string',value='X' if '_x_' in slug else 'Y'))]})
            if slug == 'parcel_date_10': q=q.model_copy(update={'time':q.time.model_copy(update={'start':'2026-08-02'})})
            if slug == 'parcel_row_count_4': q=q.model_copy(update={'operator':'count','metric_ids':['m_receipts']})
            a=f.run(q); assert a.kind=='ok',a
            value=ORACLE['parcel'][{'parcel_all_17':'all','parcel_depot_x_5':'X','parcel_depot_y_12':'Y',
                                 'parcel_date_10':'2026-08-02','parcel_row_count_4':'row_count'}[slug]]
            assert a.value.result.rows==[[value]] and a.value.result.completeness.status=='complete'
            assert a.value.result.columns[-1].label==('记录数' if slug.endswith('count_4') else '配送件数')
        elif slug.startswith('failure_'):
            settings = {'timeout_ms': 10000}
            if slug == 'failure_sentinel_byte_limit': settings['max_bytes'] = 350
            f = fixture(variation='LARGE' if slug == 'failure_sentinel_byte_limit' else None,
                        query_settings=settings)
            plan,c,ctx=f.prepare(proposal('Q08'),limit=2 if slug.endswith('byte_limit') else None)
            assert c.kind=='ok',c
            token=f.token; thread=None; errors=[]; stopped=Event()
            if slug in {'failure_query_timeout','failure_query_cancel','failure_revocation_during_execute'}:
                barrier=f.root/'barrier'; f.spy.barrier=str(barrier)
                if slug=='failure_revocation_during_execute':
                    def act():
                        if slug=='failure_query_cancel': token.cancelled=True
                        else: f.revoke()
                    thread,errors=after_barrier(barrier,act,stopped=stopped)
            elif slug=='failure_revocation_before_execute': f.revoke()
            elif slug=='failure_source_unavailable': f.path.rename(f.root/'offline.duckdb')
            started=time.monotonic()
            try:
                if slug=='failure_query_cancel':
                    # Cancel synchronously after the real spawn returns, so a
                    # slow child import cannot prevent the cancellation signal.
                    with on_spawn(lambda:setattr(token,'cancelled',True)) as events:
                        a,joined=execute_thread(lambda:f.executor.execute(c.value.bundle,ctx,token),timeout=25,
                            on_timeout=lambda:setattr(token,'cancelled',True))
                    assert len(events)==1
                    assert time.monotonic()-events[0]['action_completed'] < 10
                    outcome.update(spawn_cancellation=events,**joined)
                else: a=f.executor.execute(c.value.bundle,ctx,token)
            finally:
                stopped.set()
                if thread:
                    thread.join(timeout=10)
                    assert not thread.is_alive()
            if thread: assert not errors
            assert a.kind=='error',a
            expected_code={'failure_query_timeout':'query_timeout','failure_query_cancel':'interrupted',
                'failure_revocation_before_execute':'stale_authorization','failure_revocation_during_execute':'stale_authorization',
                'failure_sentinel_byte_limit':'resource_limit','failure_source_unavailable':'source_unavailable'}[slug]
            assert a.error.code==expected_code,a
            assert f.records[-1].result_id is None and f.records[-1].materialized_rows==0
            if slug=='failure_query_timeout':
                assert time.monotonic()-started>=10 and (f.root/'barrier').exists()
                assert f.executor.last_ready_at is not None
                assert time.monotonic()-f.executor.last_ready_at>=10
                assert a.error.safe_context.stage == 'query_execution'
            if slug.endswith('before_execute'): assert analysis_calls(f.log)==[]
            if slug.endswith('byte_limit'): assert f.records[-1].observed_rows==3
            if slug in {'failure_query_timeout','failure_query_cancel','failure_revocation_during_execute'}:
                assert f.executor.last_child_exit is not None
            if slug=='failure_query_cancel':
                closing=fixture(query_settings={'timeout_ms':10000})
                closing.spy.close_delay_seconds=1.5
                _,compiled,context=closing.prepare(proposal('Q08'))
                with on_reap(lambda:setattr(closing.token,'cancelled',True), prepare_startup=True) as events:
                    cancelled,joined=execute_thread(lambda:closing.executor.execute(
                        compiled.value.bundle,context,closing.token),timeout=CLOSE_CANCELLATION_OBSERVATION_SECONDS,
                        on_timeout=lambda:setattr(closing.token,'cancelled',True))
                assert cancelled.kind=='error' and cancelled.error.code=='interrupted'
                assert len(events)==1 and closing.executor.last_child_exit is not None
                assert closing.records[-1].observed_rows>0
                assert closing.records[-1].materialized_rows==0 and closing.records[-1].result_id is None
                assert closing.completed_outputs==[]
                outcome['eof_cancellation']={'events':events,**joined}
            if slug=='failure_source_unavailable':
                # Receiving all rows/EOF must not hide abnormal native teardown.
                failed=fixture(query_settings={'timeout_ms':10000})
                failed.spy.close_exit_code=7
                a=failed.run(proposal('Q08'))
                assert a.kind=='error' and a.error.code=='source_unavailable'
                assert failed.executor.last_child_exit==7
                assert failed.records[-1].result_id is None and failed.records[-1].materialized_rows==0
        elif slug.startswith('refresh_'):
            f=fixture(); p,c,ctx=f.prepare(proposal('Q09')); assert p.kind=='ok' and c.kind=='ok'
            recipe=p.value.recipes[0]; cat=f.auth.authorized_catalog(ctx,CatalogRelease.model_validate(f.graph['catalog_release_fixture'])).value
            pins=p.value.plan.pins
            if slug!='refresh_same_snapshot_new_ids':
                graph=json.loads(json.dumps(f.graph))
                if slug=='refresh_new_source_rebuild':
                    changed=fixture(variation='V1'); graph['snapshot']=changed.graph['snapshot']
                    import shutil
                    from openbi.domain.hashing import bytes_hash
                    path=f.root/'refreshed.duckdb';shutil.copy2(changed.path,path);stat=path.stat()
                    f.resources.record=f.resources.record.model_copy(update={'canonical_path':str(path),'device_id':str(stat.st_dev),'file_id':str(stat.st_ino),'content_hash':bytes_hash(path.read_bytes())})
                snap=graph['snapshot'];snap['object_id']='snap_refreshed'
                contracts=graph['confirmed_contracts_fixture']
                for i,record in enumerate(contracts):
                    record['object_id']='contract_refreshed_'+str(i);record['source_snapshot_id']='snap_refreshed'
                    if slug=='refresh_incompatible_source': record['unit']='MWh'
                full=graph['catalog_release_fixture'];full['object_id']='catalog_refreshed';full['source_snapshot_id']='snap_refreshed';full['release_no']=2
                full['contract_ids']=[r['object_id'] for r in contracts]
                for pair in full['metrics']:pair['contract_id']=next(r['object_id'] for r in contracts if r['metric_id']==pair['metric_id'])
                full['content_hash']=content_hash('catalog_release',full)
                with f.db.transaction() as sql:
                    store=Artifacts(f.db,sql);store.put(SourceSnapshot.model_validate(snap),f.acl)
                    for record in contracts:store.put(ContractRecord.model_validate(record),f.acl)
                    store.put(CatalogRelease.model_validate(full),f.acl)
                cat=f.auth.authorized_catalog(ctx,CatalogRelease.model_validate(full)).value
                pins=pins.model_copy(update={'source_snapshot_id':'snap_refreshed','catalog_release_id':'catalog_refreshed'})
            a=f.planner.rebuild(recipe,cat,ctx,pins)
            if slug=='refresh_incompatible_source': assert a.kind=='error' and a.error.code=='stale_catalog'
            else:
                assert a.kind=='ok',a
                assert a.value.plan.object_id!=p.value.plan.object_id and a.value.queries[0].object_id!=p.value.queries[0].object_id
                assert recipe==p.value.recipes[0] and a.value.plan.pins==pins
                if slug=='refresh_new_source_rebuild':
                    md=f.planner.repository.metadata(ctx,cat,pins);scope=f.planner.repository.scope(ctx,recipe.proposal,md)
                    compiled=f.compiler.compile(a.value.queries[0],cat,scope);assert compiled.kind=='ok',compiled
                    f.spy.query_id=compiled.value.bundle.query_id
                    execution=f.executor.execute(compiled.value.bundle,ctx,f.token);assert execution.kind=='ok',execution
                    assert execution.value.result.rows==[[None]] and execution.value.result.completeness.missing_cells==1
                    assert execution.value.record.data_revision==snap['data_revision'] and execution.value.record.data_revision!=f.graph['snapshot']['data_revision']
        else:
            assert slug in {'metric_label_metadata','approved_ir_refs','bundle_evidence_separation','version_pins',
                'recipe_semantic_signature','execution_record','decimal_date_types','result_row_width','complete_cell_quality','facts_cell_binding'}
            f=fixture();p,c,ctx=f.prepare(proposal('Q13'));assert c.kind=='ok',c
            a=f.executor.execute(c.value.bundle,ctx,f.token);assert a.kind=='ok',a;r=a.value.result
            if slug=='metric_label_metadata':
                assert r.columns[-1].label==next(m['label'] for m in f.graph['catalog_release_fixture']['metrics'] if m['metric_id']=='m_used')
                full=json.loads(json.dumps(f.graph['catalog_release_fixture']));full['object_id']='catalog_named';full['release_no']=2
                for metric in full['metrics']:
                    if metric['metric_id']=='m_used':metric['label']='Confirmed observed demand'
                full['content_hash']=content_hash('catalog_release',full)
                with f.db.transaction() as transaction:Artifacts(f.db,transaction).put(CatalogRelease.model_validate(full),f.acl)
                f.graph['catalog_release_fixture']=full
                named=f.run(proposal('Q13',title='Untrusted caption'));assert named.kind=='ok',named
                assert named.value.result.columns[-1].label=='Confirmed observed demand' and named.value.result.pins.catalog_release_id=='catalog_named'
                assert named.value.result.rows==r.rows
            elif slug=='approved_ir_refs':
                forged=p.value.queries[0].model_copy(update={'metric_id':'m_hidden'})
                cat=f.auth.authorized_catalog(ctx,CatalogRelease.model_validate(f.graph['catalog_release_fixture'])).value
                md=f.planner.repository.metadata(ctx,cat,p.value.plan.pins);scope=f.planner.repository.scope(ctx,proposal('Q13'),md)
                calls=len(analysis_calls(f.log));assert f.compiler.compile(forged,cat,scope).error.code=='unsafe_sql';assert len(analysis_calls(f.log))==calls
            elif slug=='bundle_evidence_separation':
                assert c.value.evidence.sql_template is None and c.value.evidence.redacted
                assert 'parameters' not in c.value.evidence.model_dump() and c.value.bundle.parameters
            elif slug=='version_pins': assert r.pins==a.value.record.pins==c.value.bundle.pins==p.value.plan.pins
            elif slug=='recipe_semantic_signature':
                from openbi.planning.validate import signature
                cat=f.auth.authorized_catalog(ctx,CatalogRelease.model_validate(f.graph['catalog_release_fixture'])).value
                md=f.planner.repository.metadata(ctx,cat,p.value.plan.pins);scope=f.planner.repository.scope(ctx,proposal('Q13'),md)
                renamed=md.catalog.model_copy(update={'metrics':[m.model_copy(update={'label':'Renamed'}) for m in md.catalog.metrics]})
                assert signature(replace(md,catalog=renamed),md.contract('m_used'),scope,proposal('Q13'))==p.value.recipes[0].semantic_signature
            elif slug=='execution_record':
                assert a.value.record.state=='completed' and a.value.record.result_id==r.object_id and a.value.record.ended_at>=a.value.record.started_at
                imports = [row for row in read_log(f.spy.lifecycle) if row['stage']=='query_imports']
                assert len(imports)==1 and imports[0]['pid']==f.executor.last_child_pid
                forbidden = ('openbi.config', 'openbi.domain.contracts', 'openbi.storage',
                             'openbi.api', 'openbi.runtime', 'openbi.execution.runner')
                assert not any(name.startswith(forbidden) for name in imports[0]['modules'])
                assert imports[0]['main_file'] is None
                outcome['query_child_imports'] = imports[0]
            elif slug=='decimal_date_types': assert r.rows==ORACLE['questions']['Q13']['expected_rows'] and all(type(v) is str for row in r.rows for v in row)
            elif slug=='result_row_width':
                raw=r.model_dump(mode='json');raw['rows'][0].append('extra')
                with pytest.raises(ValueError):validate_domain('ResultEnvelope',raw)
            elif slug=='complete_cell_quality':
                raw=r.model_dump(mode='json');raw['cell_quality']=[]
                with pytest.raises(ValueError):validate_domain('ResultEnvelope',raw)
            elif slug=='facts_cell_binding':
                facts=FactBuilder().build_facts(r).value.model_dump(mode='json');facts['facts'][0]['value']='947.00'
                with pytest.raises(ValueError):validate_domain('FactSet',facts,{'ResultEnvelope':r.model_dump(mode='json')})
        outcome['status']='PASS'
    finally:
        outcome['case_id']=case_id
        outcome['oracle_sha256']=hashlib.sha256(ORACLE_PATH.read_bytes()).hexdigest()
        persisted=[]
        for f in fixtures:
            with f.db.transaction(write=False) as transaction:
                for record in f.records:
                    if record.state!='running':
                        saved=Artifacts(f.db,transaction).get('w_demo','execution_record',record.execution_id,ExecutionRecord)
                        assert saved==record
                        persisted.append(saved.model_dump(mode='json'))
        raw_refs=[]
        for index,f in enumerate(fixtures):
            log_ref=case_id+'-driver-'+str(index)+'.jsonl'
            log_bytes=f.log.read_bytes() if f.log.exists() else b''
            (evidence/log_ref).write_bytes(log_bytes)
            raw_refs.append({'kind':'driver','ref':log_ref,'sha256':hashlib.sha256(log_bytes).hexdigest()})
            lifecycle=Path(f.spy.lifecycle)
            lifecycle_ref=case_id+'-lifecycle-'+str(index)+'.jsonl'
            lifecycle_bytes=lifecycle.read_bytes() if lifecycle.exists() else b''
            (evidence/lifecycle_ref).write_bytes(lifecycle_bytes)
            raw_refs.append({'kind':'spawn_lifecycle','ref':lifecycle_ref,
                'sha256':hashlib.sha256(lifecycle_bytes).hexdigest()})
            with f.db.transaction(write=False) as transaction:
                artifacts=Artifacts(f.db,transaction)
                for record in f.records:
                    if record.state!='running':
                        stored=artifacts.row('w_demo','execution_record',record.execution_id)
                        raw=f.db.store.read(stored['storage_ref'],stored['file_hash'])
                        record_ref=case_id+'-'+record.execution_id+'.json'
                        (evidence/record_ref).write_bytes(raw)
                        raw_refs.append({'kind':'persisted_execution_record','ref':record_ref,'sha256':hashlib.sha256(raw).hexdigest()})
        outcome['raw_refs']=raw_refs
        outcome['persisted_terminal_records']=persisted
        outcome['returned_execution_outputs']=[output.model_dump(mode='json') for f in fixtures for output in f.completed_outputs]
        outcome['approved_programs']=[{'bundle':bundle.model_dump(mode='json'),
            'ir':program.ir.model_dump(mode='json'), 'diagnostic_sql':program.diagnostic_sql,
            'diagnostic_parameters':[p.model_dump(mode='json') for p in program.diagnostic_parameters],
            'ast_nodes':sorted({type(node).__name__ for sql in (program.sql, program.diagnostic_sql)
                for node in parse(sql).walk()})} for f in fixtures for bundle,program in f.compiler._programs.values()]
        outcome['driver_windows']=[{'log':str(f.log),'events':read_log(f.log),'records':[r.model_dump(mode='json') for r in f.records],
            'child_pid':f.executor.last_child_pid,'child_exit':f.executor.last_child_exit,
            'execution_timings':f.execution_timings,'lifecycle':read_log(f.spy.lifecycle)} for f in fixtures]
        (evidence/(case_id+'.json')).write_text(json.dumps(outcome,ensure_ascii=False,indent=2)+'\n')
        for f in fixtures:f.db.close()
