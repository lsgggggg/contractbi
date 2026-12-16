"""Synthetic inputs and literal oracles for the frozen presentation checkpoint."""
from __future__ import annotations

import ast
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import replace
from functools import partial
import json
from pathlib import Path
from unittest.mock import patch

import jsonschema
from pydantic import ValidationError

from openbi.domain.contracts import (
    DashboardDocument, DashboardReadView, DocumentVersion, EditProposal, FactSet,
    GovernedPlan, PresentationSpec, QueryEvidence, ResultEnvelope, RunBinding,
)
from openbi.domain.contracts.auxiliary import Ok, Err
from openbi.domain.contracts.roots import Widget
from openbi.domain.hashing import content_hash
from openbi.presentation import bindings, edits, layout, render_rules
from tests.support.workbench.renderers import assert_renderer, assert_presentation_edit, assert_chart_gaps

HASH = 'sha256:' + '1' * 64
CLOCK = '2026-10-02T00:00:00Z'
PINS = {'source_snapshot_id':'source1','catalog_release_id':'catalog1','policy_version':1,
        'compiler_version':'0.1.0','contract_schema_version':'1.0.0','renderer_version':'0.1.0'}
CASES = {}


def register(layer, slug, function):
    CASES[f'workbench.{layer}.{slug}'] = function


def base(kind, identity):
    return {'schema_version':f'openbi/{kind}/v1','object_id':identity,'workspace_id':'workspace1',
            'provenance':{'origin':'synthetic','producer':'presentation_fixture','parents':[]}}


def success(value):
    assert isinstance(value, Ok), value
    return value.value


def refused(value, code):
    assert isinstance(value, Err), value
    assert value.error.code == code, value


def change(value, **fields):
    data=value.model_dump(mode='json'); data.update(fields)
    return type(value).model_validate(data)


def fixture(display='number', *, status='complete', rows=None, x_type='string', quality=None, logical_type='decimal'):
    columns=[{'field_id':'value','label':'Measure','logical_type':logical_type,'nullable':True,'unit':'rows' if logical_type=='integer' else 'kWh'}]
    if display in ('bar','line'):
        columns.insert(0,{'field_id':'d_axis','label':'Axis','logical_type':x_type,'nullable':True,'unit':None})
    if rows is None:
        rows=[['72.00']] if len(columns)==1 else (
            [['2026-09-29','24.00'],['2026-09-30','48.00']] if x_type=='date' else [['A','24.00'],['B','48.00']])
    missing=sum(row[-1] is None for row in rows)
    completeness={'status':status,'expected_entities':None,'observed_entities':None,
                  'missing_cells':missing,'reason_code':'result_limit' if status=='truncated' else None}
    qualities=[{'row_index':i,'field_id':'value','status':quality or ('complete' if r[-1] is not None else 'missing')}
               for i,r in enumerate(rows)]
    result=ResultEnvelope.model_validate(base('result_envelope','result1') | {
        'execution_id':'exec1','query_id':'query1','data_revision':'data1','pins':PINS,'as_of':CLOCK,
        'columns':columns,'rows':rows,'row_count':len(rows),'completeness':completeness,
        'cell_quality':qualities,'authorization_fingerprint':HASH})
    facts=FactSet.model_validate(base('fact_set','facts1') | {'result_id':'result1','completeness':completeness,'facts':[]})
    plan=GovernedPlan.model_validate(base('governed_plan','plan1') | {
        'request_id':'request1','proposal_id':'proposal1','pins':PINS,'query_ids':['query1'],
        'dependencies':[],'contract_ids':['contract1'],'access_context_id':'context1',
        'permit_id':None,'guarantee_status':'none'})
    spec=PresentationSpec(display=display,title='Measure',locale='en')
    return plan,result,facts,spec


def document_fixture(display='number', **kwargs):
    p,r,f,s=fixture(display,**kwargs)
    return success(bindings.present(p,[r],[f],s)),r


def version(document, *, identity='version1', parent=None, kind='create'):
    data=base('document_version',identity) | {
        'dashboard_id':document.object_id,'parent_version_id':parent,'base_version_id':parent,
        'document_snapshot':document.model_dump(mode='json'),'recipe_plan_ids':['plan1'],
        'created_by':'actor1','created_at':CLOCK,'change_kind':kind}
    return DocumentVersion.model_validate(data | {'content_hash':content_hash('document_version',data)})


def view_fixture(display='number', **kwargs):
    p,r,f,s=fixture(display,**kwargs)
    document=success(bindings.present(p,[r],[f],s)); v=version(document)
    ev=QueryEvidence.model_validate(base('query_evidence','evidence1') | {
        'query_id':'query1','plan_id':'plan1','metric_ids':['metric1'],'contract_ids':['contract1'],
        'pins':PINS,'dialect':'duckdb','sql_template':None,'parameter_names':[],
        'explanation_codes':[],'ast_hash':HASH,'redacted':True})
    e={'widget_id':document.widgets[0].widget_id,'document_query_id':'query1','recipe_id':'recipe1',
       'plan_id':'plan1','query_id':'query1','execution_id':'exec1','result_id':'result1',
       'fact_set_id':'facts1','evidence_id':'evidence1','pins':PINS,'data_revision':'data1'}
    b=RunBinding.model_validate({'binding_id':'binding1','workspace_id':'workspace1',
        'dashboard_id':document.object_id,'version_id':v.object_id,'actor_id':'actor1','auth_version':1,
        'authorization_fingerprint':HASH,'revision':1,'base_binding_revision':0,'run_id':'run1',
        'job_id':'job1','mode':'create','created_at':CLOCK,'entries':[e]})
    return DashboardReadView(version=v,binding=b,binding_revision=1,
        refresh={'state':'ready','job_id':None,'error':None},results=[r],facts=[f],evidence=[ev])


def proposal(view, action=None, **overrides):
    data=base('edit_proposal','edit1') | {'dashboard_id':view.version.dashboard_id,
        'base_version_id':view.version.object_id,
        'target_widget_id':view.version.document_snapshot.widgets[0].widget_id,
        'action':action or {'kind':'restyle','title':'Updated','color_token':'slate','show_labels':False}}
    data.update(overrides)
    return EditProposal.model_validate(data)


def apply(view, prop=None, **overrides):
    params={'current_head_id':view.version.object_id,'new_version_id':'version2',
            'created_by':'actor1','created_at':CLOCK}; params.update(overrides)
    return edits.apply_edit(view,prop or proposal(view),**params)


def matrix_valid(display):
    document,result=document_fixture(display,x_type='date' if display=='line' else 'string')
    assert success(bindings.validate_bindings(document.widgets[0],result)) is True
    if display=='number': assert [(b.role,b.field_id) for b in document.widgets[0].bindings]==[('value','value')]
    if display=='table': assert [(b.role,b.field_id) for b in document.widgets[0].bindings]==[('detail','value')]
    if display in ('bar','line'): assert [(b.role,b.field_id) for b in document.widgets[0].bindings]==[('x','d_axis'),('y','value')]


for display in ('number','table','bar','line'):
    register('UNIT',display+'_valid',partial(matrix_valid,display))


def incompatible(kind):
    if kind=='number_type_refused':
        p,r,f,s=fixture(); cols=r.model_dump()['columns'];cols[0]['logical_type']='string';r=change(r,columns=cols)
    elif kind=='number_row_count_refused': p,r,f,s=fixture(rows=[['1.00'],['2.00']])
    elif kind=='bar_axis_refused': p,r,f,s=fixture('bar',x_type='integer',rows=[[1,'72.00']])
    elif kind=='line_axis_refused': p,r,f,s=fixture('line')
    elif kind=='line_order_refused': p,r,f,s=fixture('line',x_type='date',rows=[['2026-09-30','1.00'],['2026-09-29','2.00']])
    elif kind=='line_duplicate_refused': p,r,f,s=fixture('line',x_type='date',rows=[['2026-09-30','1.00'],['2026-09-30','2.00']])
    else:
        p,r,f,s=fixture('bar'); cols=r.model_dump()['columns'];cols.insert(1,{'field_id':'d_other','label':'Other','logical_type':'string','nullable':False,'unit':None})
        r=change(r,columns=cols,rows=[['A','X','24.00'],['B','X','48.00']])
    refused(bindings.present(p,[r],[f],s),'unsupported_display')


for slug in ('number_type_refused','number_row_count_refused','bar_axis_refused','line_axis_refused','line_order_refused','line_duplicate_refused','chart_ambiguous_refused'):
    register('UNIT',slug,partial(incompatible,slug))


def line_fractional():
    d,r=document_fixture('line',x_type='datetime',rows=[['2026-09-30T00:00:00.1234561Z','1.00'],['2026-09-30T00:00:00.1234562Z','2.00']])
    assert success(bindings.validate_bindings(d.widgets[0],r))
    reversed_result=change(r,rows=list(reversed(r.rows)))
    refused(bindings.validate_bindings(d.widgets[0],reversed_result),'invalid_bindings')
register('UNIT','line_fractional_order',line_fractional)


def bad_binding(kind):
    d,r=document_fixture('bar'); w=d.widgets[0]; data=w.model_dump(mode='json')
    if kind=='table_order_refused':
        data['type']='table';data['bindings']=[{'role':'detail','field_id':'value'},{'role':'detail','field_id':'d_axis'}]
    elif kind=='unknown_field_refused': data['bindings'][0]['field_id']='unknown'
    elif kind=='duplicate_binding_refused': data['bindings'].append(deepcopy(data['bindings'][0]))
    else: data['bindings'][0]['role']='detail'
    refused(bindings.validate_bindings(Widget.model_validate(data),r),'invalid_bindings')
for slug in ('table_order_refused','unknown_field_refused','duplicate_binding_refused','role_refused'):
    register('UNIT',slug,partial(bad_binding,slug))


def grids(kind):
    d,_=document_fixture();w=d.widgets[0];widgets=[w]
    if kind in ('grid_touching','grid_overlap_refused'):
        second=change(w,widget_id='widget2',grid={'x':0,'y':2 if kind=='grid_touching' else 1,'w':12,'h':2});widgets.append(second)
    elif kind=='grid_overflow_refused': widgets=[change(w,grid={'x':1,'y':0,'w':12,'h':2})]
    elif kind in ('grid_negative_refused','grid_zero_refused'):
        from openbi.domain.contracts.roots import Grid
        invalid=Grid.model_construct(x=-1 if kind=='grid_negative_refused' else 0,y=0,w=0 if kind=='grid_zero_refused' else 12,h=2)
        widgets=[w.model_copy(update={'grid':invalid})]
    elif kind in ('layout_four_widgets','layout_five_refused'):
        widgets=[change(w,widget_id=f'widget{i}',grid={'x':0,'y':i*2,'w':12,'h':2}) for i in range(4 if kind=='layout_four_widgets' else 5)]
    elif kind=='widget_duplicate_refused': widgets=[w,change(w,grid={'x':0,'y':2,'w':12,'h':2})]
    outcome=layout.validate_layout(widgets)
    if kind in ('grid_valid','grid_touching','layout_four_widgets'): assert success(outcome)
    else: refused(outcome,'invalid_bindings')
for slug in ('grid_valid','grid_touching','grid_overlap_refused','grid_overflow_refused','grid_negative_refused','grid_zero_refused','layout_four_widgets','layout_five_refused','widget_duplicate_refused'):
    register('UNIT',slug,partial(grids,slug))


def n01(kind):
    p,r,f,s=fixture('bar');a=success(bindings.present(p,[r],[f],s))
    bspec=change(s,**{'n01_display':{'display':'table'},'n01_title':{'title':'A new title'},'n01_locale':{'locale':'zh-CN'},'n01_default_title':{'title':None},'n01_pure_deterministic':{}}[kind])
    if kind=='n01_pure_deterministic':
        before=[o.model_dump(mode='json') for o in (p,r,f,s)]
        # Read code before guarding every I/O path used by a state/query service.
        for module in (bindings,edits,layout,render_rules):
            tree=ast.parse(Path(module.__file__).read_text())
            imports=[node.module or '' for node in ast.walk(tree) if isinstance(node,ast.ImportFrom)]
            assert not any(name.startswith(('openbi.storage','openbi.execution','openbi.application','openbi.workspace')) for name in imports)
        def poison(*args,**kwargs): raise AssertionError('presentation attempted I/O')
        with ExitStack() as stack:
            for target in ('builtins.open','pathlib.Path.open','sqlite3.connect','socket.socket','subprocess.run','os.system'):
                stack.enter_context(patch(target,side_effect=poison))
            b=success(bindings.present(p,[r],[f],bspec))
        assert a.model_dump()==b.model_dump()
        assert before==[o.model_dump(mode='json') for o in (p,r,f,s)]
        b.widgets.clear(); assert len(a.widgets)==1; assert len(p.query_ids)==1
    else:
        b=success(bindings.present(p,[r],[f],bspec)); assert a!=b
        assert a.query_ids==b.query_ids==['query1']
        if kind=='n01_display': assert b.widgets[0].type=='table'
        elif kind=='n01_title': assert b.title==b.widgets[0].title=='A new title'
        elif kind=='n01_locale': assert b.locale=='zh-CN'
        else: assert b.title=='Result: Measure'
for slug in ('n01_display','n01_title','n01_locale','n01_default_title','n01_pure_deterministic'):
    register('UNIT',slug,partial(n01,slug))


def display_rules(kind):
    args={}; display='number'; field_ids=['value']; expected=[['72.00']]
    if kind=='null_missing': args={'status':'incomplete','rows':[[None]]};expected=[[None]]
    elif kind=='zero_integer': args={'rows':[[0]],'logical_type':'integer'};expected=[[0]]
    elif kind=='zero_decimal': args={'rows':[['0.00']]};expected=[['0.00']]
    elif kind=='empty_sum': args={'status':'empty','rows':[[None]]};expected=[[None]]
    elif kind=='empty_count': args={'status':'empty','rows':[[0]],'logical_type':'integer'};expected=[[0]]
    elif kind=='empty_group': display='bar';args={'status':'empty','rows':[]};expected=[];field_ids=['d_axis','value']
    elif kind=='truncated_rows': display='bar';args={'status':'truncated','rows':[['A','120.00'],['B','220.00']]};expected=args['rows'];field_ids=['d_axis','value']
    elif kind=='coverage_unknown': args={'status':'coverage_unknown','rows':[[None]],'quality':'incomplete'};expected=[[None]]
    elif kind=='incomplete_scalar': args={'status':'incomplete','rows':[[None]],'quality':'incomplete'};expected=[[None]]
    elif kind in ('mixed_cell_quality','line_no_interpolation'):
        display='line';args={'status':'incomplete','rows':[['2026-09-28','11.00'],['2026-09-29',None],['2026-09-30','0.00']],'x_type':'date'};expected=args['rows'];field_ids=['d_axis','value']
    elif kind=='decimal_exact': args={'rows':[['12345678901234567890.1234567890123456789']]};expected=args['rows']
    d,r=document_fixture(display,**args)
    if kind in ('zero_integer','empty_count'):
        data=r.model_dump(mode='json');data['columns'][-1]['logical_type']='integer';data['columns'][-1]['unit']='rows';r=ResultEnvelope.model_validate(data)
    rendered=success(render_rules.render_widget(d.widgets[0],r,'en'))
    assert_renderer(rendered,result=r,field_ids=field_ids,display_rows=expected,status=args.get('status','complete'))
    if kind in ('zero_integer','empty_count'): assert rendered.rows[0][0].text=='0'
    if kind=='zero_decimal': assert rendered.rows[0][0].text=='0.00'
    if kind=='empty_sum': assert rendered.rows[0][0].text=='No matching data'
    if kind=='coverage_unknown': assert rendered.rows[0][0].text=='Coverage unknown'
    if kind in ('null_missing','incomplete_scalar'): assert rendered.rows[0][0].text=='Missing observations'
    if kind=='truncated_rows': assert rendered.message=='Truncated result; published rows only';assert len(rendered.rows)==2
    if kind in ('mixed_cell_quality','line_no_interpolation'): assert_chart_gaps(rendered,missing_rows=[1])
    if kind=='decimal_exact': assert rendered.rows[0][0].text==expected[0][0]
for slug in ('null_missing','zero_integer','zero_decimal','empty_sum','empty_count','empty_group','truncated_rows','coverage_unknown','incomplete_scalar','mixed_cell_quality','line_no_interpolation','decimal_exact'):
    register('UNIT',slug,partial(display_rules,slug))


def invalid_locale():
    d,r=document_fixture();refused(render_rules.render_widget(d.widgets[0],r,'unknown'),'invalid_contract')
register('UNIT','invalid_locale_refused',invalid_locale)


def contracts(kind):
    p,r,f,s=fixture()
    if kind=='four_display_schema':
        root=Path(__file__).resolve().parents[3]
        schema=json.loads((root/'contracts/schemas/dashboard_document.json').read_text())
        for display in ('number','table','bar','line'):
            d,_=document_fixture(display,x_type='date' if display=='line' else 'string')
            jsonschema.Draft202012Validator(schema).validate(d.model_dump(mode='json'))
            DashboardDocument.model_validate(d.model_dump(mode='json'))
        return
    if kind=='unknown_renderer_refused':
        pins=dict(PINS,renderer_version='unknown');r=change(r,pins=pins);p=change(p,pins=pins)
        refused(bindings.present(p,[r],[f],s),'unsupported_display');return
    if kind in ('unknown_display_refused','extra_style_refused'):
        try:
            if kind=='unknown_display_refused': PresentationSpec(display='pie',title=None,locale='en')
            else:
                d,_=document_fixture();raw=d.model_dump(mode='json');raw['widgets'][0]['style']['option']={'script':'forbidden'};DashboardDocument.model_validate(raw)
        except ValidationError: return
        raise AssertionError('contract accepted invalid field')
    if kind=='result_shape_refused': r=change(r,row_count=2)
    elif kind=='result_cell_type_refused': r=change(r,rows=[[72]])
    elif kind.startswith('fact_') and kind!='fact_missing_refused':
        fact={'fact_id':'fact1','kind':'scalar','row_index':0,'field_id':'value','value':'72.00','unit':'kWh'}
        if kind=='fact_value_refused': fact['value']='73.00'
        if kind=='fact_unit_refused': fact['unit']='wrong'
        if kind=='fact_scalar_truncated_refused': r=change(r,completeness=dict(r.model_dump()['completeness'],status='truncated'))
        f=change(f,completeness=r.completeness.model_dump(),facts=[fact])
        if kind=='fact_scope_refused': f=change(f,workspace_id='other')
    elif kind=='plan_pins_refused': p=change(p,pins=dict(PINS,source_snapshot_id='other'))
    elif kind=='result_query_refused': r=change(r,query_id='other')
    elif kind=='document_no_data_payload':
        d=success(bindings.present(p,[r],[f],s));raw=d.model_dump(mode='json')
        assert not {'rows','sql','result_id','execution_id'} & set(raw)
        assert not {'rows','sql','result_id','execution_id'} & set(raw['widgets'][0]);return
    outcome=bindings.present(p,[] if kind=='result_missing_refused' else [r],[] if kind=='fact_missing_refused' else [f],s)
    refused(outcome,'invalid_contract' if kind in ('result_shape_refused','result_cell_type_refused') else 'invalid_bindings')
for slug in ('four_display_schema','unknown_renderer_refused','unknown_display_refused','extra_style_refused','result_shape_refused','result_cell_type_refused','fact_value_refused','fact_unit_refused','fact_scalar_truncated_refused','fact_scope_refused','plan_pins_refused','result_query_refused','result_missing_refused','fact_missing_refused','document_no_data_payload'):
    register('CONTRACT',slug,partial(contracts,slug))


def edit_cases(kind):
    view=view_fixture('bar');prop=proposal(view);params={};before=view.model_dump(mode='json')
    if kind=='edit_switch_table_no_query': prop=proposal(view,{'kind':'switch_table'})
    elif kind=='edit_stale_base_refused': prop=proposal(view,base_version_id='stale')
    elif kind=='edit_historical_refused': params['current_head_id']='new_head'
    elif kind=='edit_reused_version_refused': params['new_version_id']='version1'
    elif kind=='edit_scope_refused': prop=proposal(view,workspace_id='other')
    elif kind=='edit_actor_refused': params['created_by']='other'
    elif kind=='edit_widget_refused': prop=proposal(view,target_widget_id='missing')
    elif kind=='edit_denied_refused': view=change(view,refresh={'state':'denied','job_id':None,'error':None})
    elif kind=='edit_stale_authorization_refused': view=change(view,refresh={'state':'stale','job_id':None,'error':None})
    def poison(*args,**kwargs): raise AssertionError('edit triggered query or state I/O')
    with ExitStack() as stack:
        for target in ('builtins.open','pathlib.Path.open','sqlite3.connect','socket.socket','subprocess.run'):
            stack.enter_context(patch(target,side_effect=poison))
        outcome=apply(view,prop,**params)
    expected={'edit_stale_base_refused':'version_conflict','edit_historical_refused':'version_conflict',
        'edit_reused_version_refused':'version_conflict','edit_scope_refused':'access_denied',
        'edit_actor_refused':'access_denied','edit_widget_refused':'invalid_bindings',
        'edit_denied_refused':'access_denied','edit_stale_authorization_refused':'stale_authorization'}
    if kind in expected: refused(outcome,expected[kind]);return
    after=success(outcome);assert_presentation_edit(view.version,after)
    assert before==view.model_dump(mode='json')
    assert after.content_hash==content_hash('document_version',after.model_dump(mode='json'))
    if kind=='edit_switch_table_no_query':
        w=after.document_snapshot.widgets[0];assert w.type=='table'
        assert [(b.role,b.field_id) for b in w.bindings]==[('detail','d_axis'),('detail','value')]
    else:
        assert after.document_snapshot.widgets[0].title=='Updated'
        assert after.document_snapshot.widgets[0].style.color_token=='slate'
        assert after.document_snapshot.widgets[0].style.show_labels is False
    if kind=='edit_unrelated_fields':
        old=view.version.document_snapshot.model_dump(mode='json');new=after.document_snapshot.model_dump(mode='json')
        for data in (old,new):
            for field in ('title','style'): data['widgets'][0].pop(field)
        assert old==new
    if kind=='edit_chain_hash':
        binding=change(view.binding,binding_id='binding2',version_id='version2',mode='presentation_copy')
        newview=change(view,version=after.model_dump(mode='json'),binding=binding.model_dump(mode='json'))
        third=success(apply(newview,proposal(newview,{'kind':'switch_table'}),new_version_id='version3'))
        assert third.parent_version_id==third.base_version_id=='version2'
        assert third.content_hash!=after.content_hash!=view.version.content_hash
        assert newview.binding.entries==view.binding.entries
        assert newview.results==view.results and newview.facts==view.facts
for slug in ('edit_restyle_no_query','edit_switch_table_no_query','edit_unrelated_fields','edit_stale_base_refused','edit_historical_refused','edit_reused_version_refused','edit_scope_refused','edit_actor_refused','edit_widget_refused','edit_denied_refused','edit_stale_authorization_refused','edit_chain_hash'):
    register('INT',slug,partial(edit_cases,slug))


def read_cases(kind):
    view=view_fixture()
    if kind=='read_actual_binding':
        result=change(view.results[0],object_id='new_result',query_id='new_query',execution_id='new_exec',rows=[['81.00']])
        facts=change(view.facts[0],result_id='new_result')
        ev=change(view.evidence[0],query_id='new_query',plan_id='new_plan')
        entries=view.binding.model_dump()['entries'];entries[0].update(result_id='new_result',query_id='new_query',execution_id='new_exec',plan_id='new_plan')
        binding=change(view.binding,entries=entries,revision=2,base_binding_revision=1,mode='same_snapshot')
        view=change(view,results=[result.model_dump()],facts=[facts.model_dump()],evidence=[ev.model_dump()],binding=binding.model_dump(),binding_revision=2)
        rendered=success(render_rules.render_view(view))[0]
        assert_renderer(rendered,result=result,field_ids=['value'],display_rows=[['81.00']],status='complete')
        assert rendered.document_query_id=='query1' and rendered.query_id=='new_query'
        assert success(bindings.resolve_widget_result(view,rendered.widget_id)).object_id=='new_result';return
    if kind=='read_no_binding_refused': view=change(view,binding=None,results=[],facts=[],evidence=[],binding_revision=0,refresh={'state':'never_run','job_id':None,'error':None})
    elif kind=='read_denied_no_cache': view=change(view,refresh={'state':'denied','job_id':None,'error':None})
    elif kind=='read_fingerprint_refused': view=change(view,binding=change(view.binding,authorization_fingerprint='sha256:'+'2'*64).model_dump())
    elif kind=='read_result_mismatch_refused': view=change(view,results=[change(view.results[0],query_id='other').model_dump()])
    elif kind=='read_evidence_mismatch_refused': view=change(view,evidence=[change(view.evidence[0],object_id='other').model_dump()])
    elif kind=='read_duplicate_entry_refused': view=change(view,binding=change(view.binding,entries=view.binding.model_dump()['entries']*2).model_dump())
    elif kind=='read_binding_revision_refused': view=change(view,binding_revision=2)
    else:
        rendered=success(render_rules.render_view(view))[0]
        assert_renderer(rendered,result=view.results[0],field_ids=['value'],display_rows=[['72.00']],status='complete')
        try: assert_renderer(replace(rendered,execution_id='wrong'),result=view.results[0],field_ids=['value'],display_rows=[['72.00']],status='complete')
        except AssertionError: return
        raise AssertionError('helper missed wrong execution')
    expected={'read_no_binding_refused':'not_ready','read_denied_no_cache':'access_denied','read_fingerprint_refused':'stale_authorization'}
    refused(render_rules.render_view(view),expected.get(kind,'invalid_bindings'))
for slug in ('read_actual_binding','read_no_binding_refused','read_denied_no_cache','read_fingerprint_refused','read_result_mismatch_refused','read_evidence_mismatch_refused','read_duplicate_entry_refused','read_binding_revision_refused','renderer_helper_consumption'):
    register('INT',slug,partial(read_cases,slug))


def additional_unit(kind):
    if kind=='chart_role_order':
        d,r=document_fixture('bar');widget=change(d.widgets[0],bindings=list(reversed(d.widgets[0].model_dump()['bindings'])))
        rendered=success(render_rules.render_widget(widget,r,'en'))
        assert_renderer(rendered,result=r,field_ids=['d_axis','value'],display_rows=[['A','24.00'],['B','48.00']],status='complete')
    elif kind=='bar_null_axis_refused':
        p,r,f,s=fixture('bar',rows=[[None,'72.00']]);refused(bindings.present(p,[r],[f],s),'unsupported_display')
    elif kind in ('number_binding_refused','table_missing_detail_refused','unknown_role_refused'):
        d,r=document_fixture('table' if kind=='table_missing_detail_refused' else 'number')
        if kind=='table_missing_detail_refused': widget=change(d.widgets[0],bindings=[])
        elif kind=='number_binding_refused': widget=change(d.widgets[0],bindings=[{'role':'detail','field_id':'value'}])
        else:
            from openbi.domain.contracts.roots import Binding
            widget=d.widgets[0].model_copy(update={'bindings':[Binding.model_construct(role='unknown',field_id='value')]})
        refused(bindings.validate_bindings(widget,r),'invalid_bindings')
    elif kind=='incomplete_scalar_suppresses_old_value':
        d,r=document_fixture(status='incomplete',rows=[['340.00']])
        rendered=success(render_rules.render_widget(d.widgets[0],r,'en'))
        assert rendered.rows[0][0].raw_value=='340.00'
        assert rendered.rows[0][0].display_value is None
        assert rendered.rows[0][0].text=='Missing observations'
    elif kind=='chinese_display_messages':
        d,r=document_fixture(status='empty',rows=[[None]])
        rendered=success(render_rules.render_widget(d.widgets[0],r,'zh-CN'))
        assert rendered.rows[0][0].text==rendered.message=='无匹配数据'
    elif kind=='line_empty_group':
        d,r=document_fixture('line',status='empty',x_type='date',rows=[])
        rendered=success(render_rules.render_widget(d.widgets[0],r,'en'))
        assert rendered.rows==() and rendered.message=='No matching data'
    else:
        p,r,f,s=fixture(status='empty',rows=[]);refused(bindings.present(p,[r],[f],s),'unsupported_display')
for slug in ('chart_role_order','bar_null_axis_refused','number_binding_refused','table_missing_detail_refused',
             'unknown_role_refused','incomplete_scalar_suppresses_old_value','chinese_display_messages',
             'line_empty_group','number_empty_group_refused'):
    register('UNIT',slug,partial(additional_unit,slug))


def additional_contract(kind):
    p,r,f,s=fixture(logical_type='integer',rows=[[0]],status='empty') if kind=='facts_empty_count_zero' else fixture()
    if kind=='plan_workspace_refused':
        p=change(p,workspace_id='other');refused(bindings.present(p,[r],[f],s),'invalid_bindings');return
    value=0 if kind in ('facts_empty_count_zero','fact_type_refused') else '72.00'
    f=change(f,facts=[{'fact_id':'fact1','kind':'scalar','row_index':0,'field_id':'value',
                     'value':value,'unit':r.columns[0].unit}])
    if kind=='fact_type_refused': refused(bindings.present(p,[r],[f],s),'invalid_bindings')
    else:
        document=success(bindings.present(p,[r],[f],s))
        rendered=success(render_rules.render_widget(document.widgets[0],r,'en'))
        assert rendered.rows[0][0].display_value==value
for slug in ('facts_complete_scalar','facts_empty_count_zero','fact_type_refused','plan_workspace_refused'):
    register('CONTRACT',slug,partial(additional_contract,slug))


def additional_integration(kind):
    if kind=='switch_all_renderers':
        for display in ('number','bar','line'):
            view=view_fixture(display,x_type='date' if display=='line' else 'string')
            after=success(apply(view,proposal(view,{'kind':'switch_table'})))
            assert_presentation_edit(view.version,after)
            assert [(b.role,b.field_id) for b in after.document_snapshot.widgets[0].bindings]==[
                ('detail',c.field_id) for c in view.results[0].columns]
        return
    view=view_fixture()
    if kind=='edit_only_title_missing_fields':
        after=success(apply(view,proposal(view,{'kind':'restyle','title':''})))
        assert after.document_snapshot.widgets[0].title==''
        assert after.document_snapshot.widgets[0].style==view.version.document_snapshot.widgets[0].style
        assert after.document_snapshot.title==view.version.document_snapshot.title;return
    if kind=='edit_multiple_widgets':
        w=view.version.document_snapshot.widgets[0]
        second=change(w,widget_id='widget_other',grid={'x':0,'y':2,'w':12,'h':2})
        doc=change(view.version.document_snapshot,widgets=[w.model_dump(),second.model_dump()])
        v=version(doc)
        entry=view.binding.entries[0].model_dump();entry['widget_id']='widget_other'
        b=change(view.binding,entries=[view.binding.entries[0].model_dump(),entry])
        view=change(view,version=v.model_dump(),binding=b.model_dump())
        after=success(apply(view));assert after.document_snapshot.widgets[1]==second
        assert len(view.binding.entries)==2 and len(view.results)==1;return
    if kind=='read_unknown_renderer_refused':
        doc=change(view.version.document_snapshot,renderer_version='unknown')
        view=change(view,version=version(doc).model_dump())
    elif kind=='read_hidden_extras_refused': view=change(view,results=[view.results[0].model_dump(),change(view.results[0],object_id='hidden').model_dump()])
    elif kind=='read_data_revision_refused':
        entry=view.binding.entries[0].model_dump();entry['data_revision']='other'
        view=change(view,binding=change(view.binding,entries=[entry]).model_dump())
    elif kind=='read_pin_mismatch_refused': view=change(view,evidence=[change(view.evidence[0],pins=dict(PINS,source_snapshot_id='other')).model_dump()])
    else: view=change(view,version=change(view.version,content_hash='sha256:'+'2'*64).model_dump())
    refused(render_rules.render_view(view),'unsupported_display' if kind=='read_unknown_renderer_refused' else 'invalid_bindings')
for slug in ('edit_only_title_missing_fields','switch_all_renderers','edit_multiple_widgets',
             'read_unknown_renderer_refused','read_hidden_extras_refused','read_data_revision_refused',
             'read_pin_mismatch_refused','read_version_hash_refused'):
    register('INT',slug,partial(additional_integration,slug))
