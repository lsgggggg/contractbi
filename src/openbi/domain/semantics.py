"""Contract-local invariants; storage, authorization and execution remain owner services."""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from .hashing import JSONValue, content_hash
from .versions import validate_pins, require_capability

JSONObject = dict[str, JSONValue]
Context = Mapping[str, JSONObject]


class ContractViolation(ValueError):
    def __init__(self, code: str, rule: str):
        self.code, self.rule = code, rule
        super().__init__(code + ': ' + rule)


def demand(condition: bool, rule: str, code: str = 'invalid_contract') -> None:
    if not condition:
        raise ContractViolation(code, rule)


def sorted_set(values: list[str], rule: str) -> None:
    demand(values == sorted(set(values)), rule)


def _time(value: JSONObject) -> None:
    demand(value['start'] <= value['end'], 'time start <= end')


def _budget(value: JSONObject) -> None:
    demand(value['attempts_used'] <= value['attempts_reserved'], 'used attempts <= reserved')
    if value['usage_status'] != 'known':
        demand(value['input_tokens'] is None and value['output_tokens'] is None, 'unknown usage stays null')
    else:
        demand(value['input_tokens'] is not None and value['output_tokens'] is not None, 'known usage has counters')
    if value['usage_status'] == 'not_called' and 'attempts_used' in value:
        demand(value['attempts_used'] == 0, 'not_called has zero attempts')


def validate_result(value: JSONObject) -> None:
    columns, rows = value['columns'], value['rows']
    demand(value['row_count'] == len(rows) <= 1000, 'published row_count matches rows')
    ids = [c['field_id'] for c in columns]
    demand(len(ids) == len(set(ids)), 'column IDs unique')
    for row in rows:
        demand(len(row) == len(columns), 'row width')
        for col, cell in zip(columns, row):
            if cell is None:
                demand(col['nullable'], 'nonnullable cell')
                continue
            kind = col['logical_type']
            if kind == 'integer':
                demand(type(cell) is int and abs(cell) <= 9007199254740991, 'integer cell')
            elif kind == 'boolean':
                demand(type(cell) is bool, 'boolean cell')
            else:
                demand(type(cell) is str, kind + ' string cell')
                if kind == 'decimal':
                    from .contracts.common import DecimalText
                    from pydantic import TypeAdapter
                    TypeAdapter(DecimalText).validate_json(json.dumps(cell))
                elif kind == 'date':
                    from .contracts.common import Date
                    from pydantic import TypeAdapter
                    TypeAdapter(Date).validate_json(json.dumps(cell))
                elif kind == 'datetime':
                    from .contracts.common import Instant
                    from pydantic import TypeAdapter
                    TypeAdapter(Instant).validate_json(json.dumps(cell))
    quality = {(q['row_index'], q['field_id']): q['status'] for q in value['cell_quality']}
    demand(len(quality) == len(value['cell_quality']), 'cell quality coordinates unique')
    expected = {(i, 'value') for i in range(len(rows)) if 'value' in ids}
    demand(set(quality) == expected, 'one quality record for each metric cell')
    for (i, field), status in quality.items():
        cell = rows[i][ids.index(field)]
        demand(status == 'complete' if cell is not None else status in {'missing','incomplete'}, 'quality matches cell')
    c = value['completeness']
    if c['status'] == 'complete':
        demand(c['missing_cells'] == 0, 'complete has no missing cells')
        demand(all(q == 'complete' for q in quality.values()), 'complete has complete metric cells')
    if c['expected_entities'] is not None and c['observed_entities'] is not None:
        demand(c['observed_entities'] <= c['expected_entities'], 'observed within authorized coverage')
    validate_pins(value['pins'])


def validate_facts(value: JSONObject, result: JSONObject) -> None:
    demand(value['result_id'] == result['object_id'], 'facts reference result', 'invalid_bindings')
    demand(value['completeness'] == result['completeness'], 'facts completeness matches result', 'invalid_bindings')
    columns = {c['field_id']: (i,c) for i,c in enumerate(result['columns'])}
    quality = {(q['row_index'],q['field_id']):q['status'] for q in result['cell_quality']}
    demand(len({f['fact_id'] for f in value['facts']}) == len(value['facts']), 'fact IDs unique')
    for f in value['facts']:
        coordinate=(f['row_index'],f['field_id'])
        demand(coordinate in quality and quality[coordinate]=='complete', 'fact from complete real cell', 'invalid_bindings')
        idx,col=columns[f['field_id']]
        demand(type(f['value']) is type(result['rows'][f['row_index']][idx]) and f['value']==result['rows'][f['row_index']][idx] and f['unit']==col['unit'], 'fact value/type/unit exactly matches cell', 'invalid_bindings')
        if f['kind']=='scalar':
            demand(result['completeness']['status'] in {'complete','empty'}, 'no scalar from incomplete aggregate', 'invalid_bindings')
            demand(len(result['rows'])==1, 'scalar is one row', 'invalid_bindings')


def instant_order_key(value: str) -> tuple[datetime, Decimal]:
    """Compare every declared fractional digit without datetime microsecond loss."""
    if '.' in value:
        whole, fraction = value[:-1].split('.',1)
        remainder=Decimal('0.'+fraction)
    else:
        whole=value[:-1];remainder=Decimal(0)
    return datetime.fromisoformat(whole+'+00:00'),remainder


def validate_document(value: JSONObject, result: JSONObject | None) -> None:
    demand(len(value['query_ids'])==1, 'first phase one document query', 'unsupported_query_shape')
    demand(len({w['widget_id'] for w in value['widgets']})==len(value['widgets']), 'widget IDs unique')
    grids=[]
    for widget in value['widgets']:
        demand(widget['query_id'] in value['query_ids'], 'widget query in document', 'invalid_bindings')
        grid=widget['grid']; x,y,w,h=(grid[k] for k in ['x','y','w','h'])
        demand(x>=0 and y>=0 and w>0 and h>0 and x+w<=12, '12 column grid', 'invalid_bindings')
        demand(all(x+w<=a or a+c<=x or y+h<=b or b+d<=y for a,b,c,d in grids), 'grid rectangles do not overlap', 'invalid_bindings')
        grids.append((x,y,w,h))
        bindings=widget['bindings']; pairs=[(b['role'],b['field_id']) for b in bindings]
        demand(len(set(pairs))==len(pairs), 'binding pairs unique', 'invalid_bindings')
        if result is None:
            continue
        columns={c['field_id']:c for c in result['columns']}; order=[c['field_id'] for c in result['columns']]
        demand(all(b['field_id'] in columns for b in bindings), 'bound fields exist', 'invalid_bindings')
        kind=widget['type']
        if kind=='number':
            demand(pairs==[('value','value')] and len(result['rows'])==1 and columns['value']['logical_type'] in {'integer','decimal'}, 'number matrix', 'invalid_bindings')
        elif kind=='table':
            demand(pairs==[('detail',field) for field in order], 'table details match ordered columns', 'invalid_bindings')
        else:
            by_role={b['role']:b['field_id'] for b in bindings}
            demand(len(bindings)==2 and set(by_role)=={'x','y'} and by_role['y']=='value', 'chart x/y matrix', 'invalid_bindings')
            demand(columns['value']['logical_type'] in {'integer','decimal'}, 'numeric chart value', 'invalid_bindings')
            x_type=columns[by_role['x']]['logical_type']
            demand(x_type in ({'string','date'} if kind=='bar' else {'date','datetime'}), 'chart x type', 'invalid_bindings')
            if kind=='line':
                coords=[row[order.index(by_role['x'])] for row in result['rows']]
                demand(all(v is not None for v in coords), 'line x nonnull', 'invalid_bindings')
                parsed=[date.fromisoformat(v) if x_type=='date' else instant_order_key(v) for v in coords]
                demand(all(a<b for a,b in zip(parsed,parsed[1:])), 'line x strictly increasing', 'invalid_bindings')


def validate_job(value: JSONObject) -> None:
    state,outcome,out=value['state'],value['outcome'],value['outputs']
    _budget(value['budget'])
    if state=='completed' and outcome=='answered':
        demand(value['error'] is None and value['clarification_id'] is None, 'answered no error or clarification')
        demand(out['plan_id'] is not None and len(out['result_ids'])>0 and out['fact_set_id'] is not None, 'answered plan/result/facts persisted')
        if value['output_mode'] in {'dashboard','both'}:
            demand(all(out[k] is not None for k in ['document_id','version_id','run_binding_id']), 'answered dashboard atomic outputs')
        else:
            demand(all(out[k] is None for k in ['document_id','version_id','run_binding_id']), 'number no document/binding')
    elif state=='completed':
        demand(outcome in {'denied','unsupported'}, 'completed business outcome')
        demand(all(v==[] if k=='result_ids' else v is None for k,v in out.items()), 'denied/unsupported no outputs')
    elif state=='waiting_clarification':
        demand(outcome=='clarification' and value['clarification_id'] is not None, 'clarification state')
    elif state in {'created','running'}:
        demand(outcome is None, 'nonterminal no outcome')
    elif state=='cancelled': demand(outcome=='cancelled','cancelled outcome')
    elif state=='interrupted': demand(outcome=='interrupted','interrupted outcome')
    elif state=='failed':
        demand(outcome in {'invalid','timeout'} and value['error'] is not None, 'failed outcome and error')


def validate_domain(name: str, value: JSONObject, context: Context | None = None) -> None:
    """Validate typed shape then local semantic rules with explicit trusted context."""
    from .contracts.registry import TYPES
    TYPES[name].validate_json(json.dumps(value,ensure_ascii=False,allow_nan=False))
    ctx=context or {}
    if 'pins' in value: validate_pins(value['pins'])
    if name=='TimeWindow': _time(value)
    if name in {'RequestProposal','QueryIR'} and value['time'] is not None: _time(value['time'])
    if name=='ConnectionSpec':
        demand('secret_ref' not in value, 'phase one no connection secret', 'unsupported_profile')
        if 'SourceSnapshot' in ctx:
            scope={s['table_id']:set(s['column_ids']) for s in value['scope']}
            demand(all(t['table_id'] in scope and all(c['column_id'] in scope[t['table_id']] for c in t['columns']) for t in ctx['SourceSnapshot']['tables']), 'snapshot inside connection scope', 'access_denied')
    elif name=='SourceSnapshot':
        demand(len({t['table_id'] for t in value['tables']})==len(value['tables']), 'table IDs unique')
        for t in value['tables']:
            cols=[c['column_id'] for c in t['columns']]
            demand(len(set(cols))==len(cols) and set(t['primary_key'])<=set(cols), 'primary key resolves in table')
            demand(len(set(t['primary_key']))==len(t['primary_key']), 'primary key no duplicates')
    elif name=='ContractRecord':
        expected={'flow':('range_sum','propagate','null','field','sum'),'snapshot':('exact_period_end','propagate','null','field','period_end'),'row_count':('row_count','not_applicable','zero','rows','count')}[value['family']]
        demand((value['time']['rule'],value['null_policy'],value['empty_policy'],value['expression']['kind'])==expected[:4], 'family aggregation contract', 'illegal_aggregation')
        demand(value['time']['dimension_id'] in value['grain'], 'time dimension in grain')
        for dimension in value['dimension_ops']:
            operator = expected[4]
            if value['family'] == 'snapshot' and dimension['dimension_id'] != value['time']['dimension_id']:
                operator = 'sum'
            demand(all(op == operator for op in dimension['operators']), 'dimension aggregation legal', 'illegal_aggregation')
    elif name in {'CatalogRelease','AuthorizedCatalog'}:
        pairs={entry['contract_id']:entry for entry in value['metrics']}
        for contract in ctx.values():
            if contract.get('schema_version') == 'openbi/contract_record/v1' and contract.get('object_id') in pairs:
                demand(pairs[contract['object_id']]['metric_id']==contract['metric_id'], 'catalog metric matches contract')
                demand(contract['source_snapshot_id']==value['source_snapshot_id'], 'catalog contract source matches')
                if value['status']=='published':
                    demand(contract['confirmation']=='confirmed', 'published confirmed contract')
        if value['status']=='published':
            demand(value['approved_by'] is not None and value['published_at'] is not None, 'published approved metadata')
            if 'ContractRecord' in ctx:
                demand(ctx['ContractRecord']['confirmation']=='confirmed' and ctx['ContractRecord']['object_id'] in value['contract_ids'], 'published confirmed contract')
        if name=='CatalogRelease':
            demand(content_hash('catalog_release',value)==value['content_hash'], 'catalog content hash')
        elif 'CatalogRelease' in ctx:
            source=ctx['CatalogRelease']
            expected=[entry for entry in source['metrics'] if entry['metric_id'] in value['allowed_metric_ids']]
            demand(value['metrics']==expected, 'authorized metrics preserve only trusted allowed metadata', 'access_denied')
            demand(value['object_id']==source['object_id'] and value['content_hash']==source['content_hash'], 'authorized catalog pins source release hash')
    elif name=='PolicyRelease':
        for entry in value['grants']+value['denies']:
            for field in ['actions','metric_ids','column_ids']: sorted_set(entry[field], 'policy '+field+' sorted unique')
            if 'admin' in entry['actions']:
                demand(entry['actions']==['admin'] and not entry['metric_ids'] and not entry['column_ids'] and not entry['row_filters'], 'admin management only', 'unsupported_policy')
        demand(content_hash('policy_release',value)==value['content_hash'], 'policy content hash')
    elif name=='RequestProposal':
        demand(len(value['metric_ids'])==1, 'phase one one metric', 'unsupported_query_shape')
        require_capability('operator',value['operator'])
    elif name=='EditProposal':
        demand(value['action']['kind']!='restyle' or len(value['action'])>1, 'restyle changes at least one field')
        if 'DocumentVersion' in ctx:
            demand(value['base_version_id']==ctx['DocumentVersion']['object_id'], 'edit base CAS', 'version_conflict')
    elif name=='ClarificationSet':
        questions={q['question_id']:{o['option_id'] for o in q['options']} for q in value['questions']}
        demand(len(questions)==len(value['questions']), 'questions unique')
        demand(all(a['question_id'] in questions and a['option_id'] in questions[a['question_id']] for a in value['answered']), 'answers only offered options')
        demand(len({a['question_id'] for a in value['answered']})==len(value['answered']), 'one answer per question')
    elif name=='GovernedPlan':
        from .references import validate_dag
        validate_dag(value['query_ids'],[(e['from'],e['to']) for e in value['dependencies']])
    elif name=='QueryIR':
        projected=set(value['dimension_ids'])|{'value'}
        demand(all(o['field_id'] in projected for o in value['order_by']), 'sort only projected fields')
        if 'ContractRecord' in ctx:
            expected={'flow':'sum','snapshot':'period_end','row_count':'count'}[ctx['ContractRecord']['family']]
            demand(value['metric_id']==ctx['ContractRecord']['metric_id'] and value['operator']==expected,'IR allowed contract aggregation','illegal_aggregation')
    elif name=='ExecutionBundle':
        demand(value['probe_max_rows']==value['max_rows']+1, 'limit+1')
        demand(value['sql_template'].count('?')==len(value['parameters']), 'compiler placeholders match bound parameters', 'unsafe_sql')
        demand(len({p['name'] for p in value['parameters']})==len(value['parameters']), 'parameter names unique')
    elif name=='ResultEnvelope':
        validate_result(value)
        if 'CatalogRelease' in ctx and 'QueryIR' in ctx:
            catalog=ctx['CatalogRelease']; query=ctx['QueryIR']
            labels={entry['metric_id']:entry['label'] for entry in catalog['metrics']}
            dimension_labels={entry['dimension_id']:entry['label'] for entry in catalog['dimensions']}
            demand(value['pins']['catalog_release_id']==catalog['object_id'], 'result label catalog version matches pins')
            for column in value['columns']:
                expected=labels.get(query['metric_id']) if column['field_id']=='value' else dimension_labels.get(column['field_id'])
                demand(expected is not None and column['label']==expected, 'result column label comes from pinned catalog')
    elif name=='FactSet' and 'ResultEnvelope' in ctx: validate_facts(value,ctx['ResultEnvelope'])
    elif name=='DashboardDocument': validate_document(value,ctx.get('ResultEnvelope'))
    elif name=='DocumentVersion':
        demand(value['document_snapshot']['object_id']==value['dashboard_id'], 'version document identity')
        if value['change_kind']=='create': demand(value['parent_version_id'] is None and value['base_version_id'] is None, 'first version no base')
        else:
            demand(value['parent_version_id'] is not None and value['base_version_id']==value['parent_version_id'], 'derived version base')
            if 'DocumentVersion' in ctx and ctx['DocumentVersion'] is not value:
                demand(value['object_id']!=ctx['DocumentVersion']['object_id'], 'immutable version ID', 'version_conflict')
        validate_document(value['document_snapshot'],ctx.get('ResultEnvelope'))
        demand(content_hash('document_version',value)==value['content_hash'], 'version content hash')
    elif name=='JobSnapshot': validate_job(value)
    elif name=='TaskEvent' and 'JobSnapshot' in ctx:
        job=ctx['JobSnapshot']
        demand(value['job_id']==job['object_id'] and value['request_id']==job['request_id'], 'event job/request')
        if value['stage']=='terminal': demand(value['seq']==job['last_seq'] and value['state']==job['state'], 'terminal event agrees with committed job')
    elif name=='BudgetReceipt': _budget(value)
    elif name in {'ModelAttempt','PublicAttempt'}:
        if value['usage_status']!='known': demand(value['input_tokens'] is None and value['output_tokens'] is None, 'unknown attempt usage stays null')
    elif name=='ExecutionRecord':
        demand(value['materialized_rows']<=value['observed_rows'], 'published rows observed')
        if value['state']=='completed': demand(value['result_id'] is not None and value['error'] is None and value['ended_at'] is not None, 'completed real execution result')
        elif value['state'] in {'failed','cancelled'}: demand(value['result_id'] is None and value['ended_at'] is not None, 'failed execution no result')
    elif name=='SessionCreateInput':
        demand(('actor_id' in value)==(value['identity_mode']=='synthetic'), 'only synthetic requires actor')
        if value['identity_mode']=='synthetic': demand(value['workspace_id'] is not None,'synthetic workspace required')
    elif name=='RunBinding':
        demand(value['revision']==value['base_binding_revision']+1, 'binding revision CAS', 'run_binding_conflict')
        demand(len({(e['widget_id'],e['document_query_id']) for e in value['entries']})==len(value['entries']), 'unique widget binding')
        if 'DocumentVersion' in ctx:
            version=ctx['DocumentVersion'];doc=version['document_snapshot']
            demand(value['workspace_id']==version['workspace_id'] and value['version_id']==version['object_id'] and value['dashboard_id']==version['dashboard_id'], 'binding/version/workspace')
            demand({e['widget_id'] for e in value['entries']}=={w['widget_id'] for w in doc['widgets']}, 'each widget resolves binding')
            demand(all(e['document_query_id'] in doc['query_ids'] for e in value['entries']), 'recipe anchor in document')
    elif name=='DashboardReadView':
        if value['binding'] is None:
            demand(value['binding_revision']==0 and not value['results'] and not value['facts'] and not value['evidence'], 'no binding no stale data')
        else:
            binding=value['binding'];ver=value['version']
            demand(value['binding_revision']==binding['revision'] and binding['version_id']==ver['object_id'] and binding['workspace_id']==ver['workspace_id'],'view current binding')
            demand({e['result_id'] for e in binding['entries']}=={r['object_id'] for r in value['results']}, 'view only binding results')
            demand({e['fact_set_id'] for e in binding['entries']}=={r['object_id'] for r in value['facts']}, 'view only binding facts')
            demand({e['evidence_id'] for e in binding['entries']}=={r['object_id'] for r in value['evidence']}, 'view only binding evidence')
    elif name=='TerminalCommit':
        validate_job(value['terminal'])
        demand(value['job_id']==value['terminal']['object_id']==value['event']['job_id'], 'atomic terminal job identity')
        demand(value['terminal']['state']==value['event']['state'] and value['terminal']['last_seq']==value['event']['seq'], 'atomic terminal sequence')
