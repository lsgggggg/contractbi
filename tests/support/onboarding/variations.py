"""Literal variation expectations; optional driver fixture only prepares inputs."""
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil

PRODUCT = Path(__file__).resolve().parents[3]


def construct(case_id: str, destination: Path) -> Path:
    if case_id not in {f'V{i}' for i in range(1,9)}: raise ValueError('unknown variation')
    shutil.copytree(PRODUCT/'samples/energy-demo', destination)
    station_file = destination/'data-spec/stations.csv'
    fact_file = destination/'data-spec/station_day.csv'
    def read(path):
        with path.open(newline='',encoding='utf-8') as stream: return list(csv.reader(stream))
    def write(path,rows):
        with path.open('w',newline='',encoding='utf-8') as stream: csv.writer(stream,lineterminator='\n').writerows(rows)
    stations, facts = read(station_file), read(fact_file)
    if case_id=='V1': facts=[r for r in facts if r[:2]!=['C','2026-09-30']]
    elif case_id=='V2': facts.append(['A','2026-09-30','14.00','120.00'])
    elif case_id=='V3': stations[-1][-1]='MWh'
    elif case_id=='V8':
        facts[0].append('secret_cost')
        for r in facts[1:]: r.append('999.00')
    write(station_file,stations);write(fact_file,facts)
    manifest=json.loads((destination/'pack.yaml').read_text())
    # Variations are independent new pack versions, never edits to the baseline.
    manifest['pack_version']='0.1.'+case_id[1:]
    if case_id=='V4': manifest['dimensions'][0]['entity_domain']=None
    for declaration in manifest['files']:
        declaration['sha256']=hashlib.sha256((destination/declaration['relative_path']).read_bytes()).hexdigest()
    (destination/'pack.yaml').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    oracle=json.loads((PRODUCT/'tests/fixtures/onboarding/variations'/f'{case_id}.json').read_text())
    (destination/'variation.json').write_text(json.dumps(oracle,ensure_ascii=False,indent=2)+'\n')
    return destination/'pack.yaml'


def renamed_csv(destination: Path) -> bytes:
    """A different table, field, entity and dates; no tenant/energy names."""
    raw=b'branch_key,event_day,item_count\nN,2026-07-01,4\nN,2026-07-02,6\nS,2026-07-01,8\n'
    destination.write_bytes(raw)
    return raw


def create_v8_database(directory: Path) -> dict:
    """Actual hidden-column source; approved snapshot preserves baseline hash.

    The raw V8 CSV has an extra physical column and is not a valid unchanged
    CSV mapping. This DuckDB fixture tests projection of an unapproved column.
    No planner/guard result is fabricated here.
    """
    from dataclasses import replace
    from fixtures import source_inputs, LIMITS, CLOCK
    from openbi.domain.contracts import PhysicalColumn
    from openbi.connections.duckdb_source import controlled_database, scan_database
    from openbi.connections.snapshot import snapshot
    directory.mkdir(parents=True, exist_ok=False)
    connection, baseline = source_inputs('energy-demo', workspace='w_v8')
    expanded = []
    for item in baseline:
        if item.table.table_id == 't_energy':
            column = PhysicalColumn(column_id='f_secret', physical_name='secret_cost', logical_type='decimal', nullable=False)
            item = replace(item, table=item.table.model_copy(update={'columns': [*item.table.columns, column]}),
                           rows=tuple({**row, 'f_secret': '999.00'} for row in item.rows))
        expanded.append(item)
    database = directory / 'data.duckdb'
    controlled_database('write', database, tuple(expanded), LIMITS)
    approved_connection = connection.model_copy(update={'kind': 'duckdb'})
    projected = scan_database(database, tuple(i.table for i in expanded), approved_connection, LIMITS)
    source = snapshot(approved_connection, projected, 'snap_v8', CLOCK)
    assert source.content_hash == snapshot(connection, baseline, 'snap_baseline', CLOCK).content_hash
    assert all(c.column_id != 'f_secret' for t in source.tables for c in t.columns)
    objects = {'connection': approved_connection.model_dump(mode='json'), 'snapshot': source.model_dump(mode='json'),
               'driver_query_calls': None, 'guard_attack': 'deferred to execution; not exercised by this fixture'}
    (directory / 'objects.json').write_text(json.dumps(objects, ensure_ascii=False, indent=2) + '\n')
    return {'approved_hash': source.content_hash, 'rows': sum(t.row_count for t in source.tables),
            'hidden_in_snapshot': False, 'artifact_sha256': hashlib.sha256(database.read_bytes()).hexdigest()}
