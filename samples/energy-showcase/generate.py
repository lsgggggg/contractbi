#!/usr/bin/env python3
"""Regenerate the checked-in synthetic pack. Import never executes this file."""
import csv
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from openbi.domain.hashing import content_hash

PACK = Path(__file__).resolve().parent
TINY = PACK.parent / 'energy-demo'
STATIONS = ('North-A', 'North-B', 'East-C', 'East-D', 'South-E', 'South-F')
MISSING_DAY = 15
WEEK = (18, 32, 41, 26, 58, -33, -52)


def dump(relative, value):
    path = PACK / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def cents(value):
    return f'{value // 100}.{value % 100:02d}'


def write_table(name, columns, rows, table_id):
    relative = f'data-spec/{name}.csv'
    path = PACK / relative
    path.parent.mkdir(exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(columns)
        writer.writerows(rows)
    return dict(relative_path=relative, sha256=sha256(path.read_bytes()).hexdigest(),
                table_id=table_id, encoding='utf-8', format='csv')


def fixtures():
    usage, meters = [], []
    for i, station in enumerate(STATIONS):
        meter = 10_000_000 + 2_500_000 * i  # opening register in hundredths of kWh
        for day in range(1, 31):
            stamp = date(2026, 9, day)
            heat = max(0, 5 - abs(9 - day)) * 17 + max(0, 6 - abs(23 - day)) * 21
            load = (370 + 71 * i + WEEK[stamp.weekday()] + heat) * 100 + (23 * day + 11 * i) % 100
            meter += load
            missing = (station, day) == ('East-D', MISSING_DAY)
            usage.append((station, stamp, '' if missing else cents(load),
                          'missing' if missing else 'reported'))
            if (station, day) != ('South-F', 30):
                meters.append((station, stamp, cents(meter)))
    return usage, meters


def build():
    usage, meters = fixtures()
    manifest = json.loads((TINY / 'pack.yaml').read_text())
    catalog = json.loads((TINY / 'semantic/catalog.json').read_text())
    manifest.update(pack_id='energy-showcase', pack_version='1.0.0')
    manifest['provenance']['generator_id'] = None  # data-only import, including at runtime
    manifest['files'] = [
        write_table('station_day', ('station_code', 'record_day', 'used_kwh', 'report_status'), usage, 't_energy'),
        write_table('meter_day', ('station_code', 'record_day', 'meter_kwh'), meters, 't_meter'),
    ]
    usage_columns = [c for c in manifest['columns'] if c['column_id'] in ('f_site', 'f_day', 'f_used')]
    meter_columns = [{**c, 'table_id': 't_meter', 'column_id': field}
                     for c, field in zip(usage_columns, ('f_meter_site', 'f_meter_day', 'f_meter'))]
    meter_columns[-1].update(physical_name='meter_kwh', nullable=False)
    manifest['columns'] = usage_columns + [
        dict(table_id='t_energy', column_id='f_report', physical_name='report_status',
             logical_type='string', nullable=False, unit=None),
    ] + meter_columns
    manifest['primary_keys'] = [
        dict(table_id='t_energy', column_ids=['f_site', 'f_day']),
        dict(table_id='t_meter', column_ids=['f_meter_site', 'f_meter_day']),
    ]
    dimensions = [
        dict(dimension_id=dimension, field=dict(table_id=table, column_id=column),
             label=label, entity_domain=list(domain) if domain else None)
        for dimension, table, column, label, domain in (
            ('d_site', 't_energy', 'f_site', 'Station', None),
            ('d_day', 't_energy', 'f_day', 'Date', None),
            ('d_report', 't_energy', 'f_report', 'Usage Report Status', None),
            ('d_meter_site', 't_meter', 'f_meter_site', 'Meter Station', STATIONS),
            ('d_meter_day', 't_meter', 'f_meter_day', 'Meter Date', None),
        )
    ]
    manifest['dimensions'] = catalog['dimensions'] = dimensions
    manifest['contracts'][0]['dimension_ops'].append({'dimension_id': 'd_report', 'operators': ['sum']})
    closing = manifest['contracts'][2]
    closing['expression']['field']['table_id'] = 't_meter'
    closing['grain'] = ['d_meter_site', 'd_meter_day']
    for item, dim in zip(closing['dimension_ops'], closing['grain']):
        item['dimension_id'] = dim
    closing['time']['dimension_id'] = 'd_meter_day'
    manifest['contracts'][1]['unit'] = 'records'
    definitions = {
        'm_used': 'Daily electricity use. Missing observations propagate through sums.',
        'm_rows': 'Count of usage records, including records with a missing value.',
        'm_meter_end': 'Cumulative meter reading on the exact requested closing date.',
    }
    dump('data-spec/definitions.json', definitions)
    definition_hash = 'sha256:' + sha256((PACK / 'data-spec/definitions.json').read_bytes()).hexdigest()
    for contract in manifest['contracts']:
        contract['evidence'][0]['content_hash'] = definition_hash
    owner = manifest['policy_template']
    owner['grants'] = owner['grants'][:2]
    owner['grants'][1]['column_ids'] = sorted(c['column_id'] for c in manifest['columns'])
    owner['content_hash'] = content_hash('policy_release', owner)
    names = {'m_used': 'Energy Used', 'm_rows': 'Record Count', 'm_meter_end': 'Closing Meter'}
    for item in catalog['metrics']:
        item['label'] = names[item['metric_id']]
    catalog['content_hash'] = content_hash('catalog_release', catalog)
    reported = [{'dimension_id': 'd_report', 'op': 'eq', 'value': {'type': 'string', 'value': 'reported'}}]
    scenarios = (
        ('showcase_stations', 'm_used', ['d_site'], 'd_day', 'sum', 'bar', reported),
        ('showcase_trend', 'm_used', ['d_day'], 'd_day', 'sum', 'line', []),
        ('showcase_closing', 'm_meter_end', ['d_meter_site'], 'd_meter_day', 'period_end', 'bar', []),
        ('showcase_total', 'm_used', [], 'd_day', 'sum', 'number', reported),
    )
    titles = (
        'Reported energy use by station', 'Daily energy use · September 1–30',
        'Closing meter · September 30', 'September reported energy use',
    )
    manifest['scenario_refs'] = []
    for (key, metric, group, time, operator, display, filters), title in zip(scenarios, titles):
        relative = f'scenarios/{key}.json'
        manifest['scenario_refs'].append(relative)
        dump(relative, {'scenario_id': key, 'proposal': {
            'schema_version': 'openbi/request_proposal/v1', 'object_id': 'prop_' + key,
            'workspace_id': 'w_showcase', 'provenance': {
                'origin': 'synthetic', 'producer': 'energy_showcase', 'parents': []},
            'intent': 'query', 'metric_ids': [metric], 'dimension_ids': group, 'filters': filters,
            'time': dict(field_dimension_id=time, start='2026-09-01', end='2026-09-30', timezone='Asia/Shanghai'),
            'operator': operator, 'display': display, 'title': title,
        }})
    dump('attribution/source.json', {
        'origin': 'synthetic', 'license_status': 'Apache-2.0',
        'description': 'Fictional station codes and deterministic load and meter series generated locally.',
        'generator': 'generate.py',
    })
    dump('pack.yaml', manifest)
    dump('semantic/catalog.json', catalog)


if __name__ == '__main__':
    build()
