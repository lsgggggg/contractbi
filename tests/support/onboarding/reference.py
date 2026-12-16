"""Standard-library independent arithmetic. No product imports allowed."""
import csv
from decimal import Decimal
from pathlib import Path
import json


def check_oracle(product: Path) -> dict:
    oracle=json.loads((product/'tests/fixtures/onboarding/oracle.json').read_text())
    with (product/'samples/energy-demo/data-spec/station_day.csv').open(newline='',encoding='utf-8') as stream:
        rows=list(csv.DictReader(stream))
    assert len(rows)==12
    questions=oracle['questions'];computed={}
    for num in range(1,15):
        key=f'Q{num:02d}';q=questions[key];p=q['proposal'];start=p['time']['start'];end=p['time']['end']
        selected=[r for r in rows if start<=r['record_day']<=end]
        for predicate in p['filters']:
            accepted=[predicate['value']['value']] if predicate['op']=='eq' else [v['value'] for v in predicate['values']]
            selected=[r for r in selected if r['station_code'] in accepted]
        if q['actor_id']=='reader_a': selected=[r for r in selected if r['station_code']=='A']
        if p['operator']=='count':out=[[len(selected)]]
        else:
            field='meter_kwh' if p['operator']=='period_end' else 'used_kwh'
            if p['operator']=='period_end':selected=[r for r in selected if r['record_day']==end]
            def sum_values(subset):
                return None if not subset or any(r[field]=='' for r in subset) else format(sum((Decimal(r[field]) for r in subset),Decimal(0)),'.2f')
            if p['dimension_ids']:
                dim=p['dimension_ids'][0];group='station_code' if dim=='d_site' else 'record_day'
                out=[[v,sum_values([r for r in selected if r[group]==v])] for v in sorted({r[group] for r in selected})]
            else:out=[[sum_values(selected)]]
        assert out==q['expected_rows'],(key,out,q['expected_rows'])
        computed[key]=out
    with (product/'samples/parcel-demo/data-spec/parcel_receipts.csv').open(newline='',encoding='utf-8') as stream:parcels=list(csv.DictReader(stream))
    independent={'all':sum(int(r['parcel_units']) for r in parcels),'X':sum(int(r['parcel_units']) for r in parcels if r['depot_key']=='X'),'Y':sum(int(r['parcel_units']) for r in parcels if r['depot_key']=='Y'),'2026-08-02':sum(int(r['parcel_units']) for r in parcels if r['delivery_date']=='2026-08-02'),'row_count':len(parcels)}
    assert independent==oracle['parcel']
    assert questions['Q12']['completeness']['missing_cells']==1 and questions['Q12']['expected_rows']==[[None]]
    assert questions['Q15']['protocol']['new_execution_count']==0
    assert questions['Q16']['error']=='illegal_aggregation'
    return {'Q01_Q14':computed,'parcel':independent,'Q15_Q16':'protocol fixtures only; actual execution deferred to execution/application/workbench'}
