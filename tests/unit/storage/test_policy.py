from copy import deepcopy
import pytest
from openbi.domain.contracts import PolicyEntry, EqPredicate, InPredicate, StringParam, AccessContext
from openbi.policy.authorize import row_range, normalize_rows, union
from openbi.policy.fingerprint import query_fingerprint
from openbi.storage.errors import StateError
from openbi.domain.hashing import canonical_json


def entries(state):
    with state.db.transaction(write=False) as c: return state.auth.policy(c,'w_demo')

def test_admin_does_not_grant_query(state):
    policy=entries(state)
    assert state.policy([g for g in policy.grants if g.actions==['admin']]).kind=='ok'
    assert state.auth.resolve_access(state.owner_sid,'w_demo','query').error.code=='access_denied'

def test_unknown_metric_default_deny(state):
    assert state.auth.authorize_query(state.ctx(),state.proposal.model_copy(update={'metric_ids':['m_missing']}),state.catalog).kind=='error'

def test_cross_workspace_context_denied(state):
    ctx=state.ctx().model_copy(update={'workspace_id':'w_other'})
    assert state.auth.authorize_query(ctx,state.proposal,state.catalog).error.code=='access_denied'

def test_forged_actor_denied(state):
    ctx=state.ctx('reader_a').model_copy(update={'actor_id':'owner1'})
    assert state.auth.authorize_query(ctx,state.proposal,state.catalog).error.code=='access_denied'

def test_empty_grant_not_wildcard(state):
    policy=entries(state)
    grants=[g for g in policy.grants if g.actor_id!='reader_a']
    grants.append(PolicyEntry(actor_id='reader_a',actions=['query','read'],metric_ids=[],column_ids=[],row_filters=[]))
    assert state.policy(grants).kind=='ok'
    assert state.auth.resolve_access(state.reader_sid,'w_demo','query').kind=='error'

def test_split_grants_do_not_combine_columns(state):
    policy=entries(state);grants=[g for g in policy.grants if g.actor_id!='reader_a']
    grants += [PolicyEntry(actor_id='reader_a',actions=['query'],metric_ids=['m_used'],column_ids=cols,row_filters=[])
              for cols in [['f_day','f_site'],['f_used']]]
    assert state.policy(grants).kind=='ok'
    assert state.auth.authorize_query(state.ctx('reader_a'),state.proposal,state.catalog).error.code=='access_denied'

def test_deny_column_precedence(state):
    policy=entries(state)
    deny=PolicyEntry(actor_id='reader_a',actions=['query'],metric_ids=[],column_ids=['f_site'],row_filters=[])
    assert state.policy(policy.grants,[deny]).kind=='ok'
    assert state.auth.authorize_query(state.ctx('reader_a'),state.proposal,state.catalog).error.code=='access_denied'

def test_reader_rls_and_full_dependency_set(state):
    scope=state.auth.authorize_query(state.ctx('reader_a'),state.proposal,state.catalog).value
    assert scope.dependency_columns==['f_day','f_site','f_used']
    assert scope.row_predicates==[EqPredicate(dimension_id='d_site',op='eq',value=StringParam(type='string',value='A'))]

def test_same_dimension_union(state):
    p=lambda s: EqPredicate(dimension_id='d_site',op='eq',value=StringParam(type='string',value=s))
    grants=[PolicyEntry(actor_id='a',actions=['query'],metric_ids=['m_used'],column_ids=['f_site'],row_filters=[p(s)]) for s in ['A','B']]
    result=normalize_rows(grants,[],state.catalog,{'f_site'})
    assert isinstance(result[0],InPredicate) and {v.value for v in result[0].values}=={'A','B'}

def test_finite_domain_complement(state):
    g=PolicyEntry(actor_id='a',actions=['query'],metric_ids=['m_used'],column_ids=['f_site'],row_filters=[])
    d=g.model_copy(update={'row_filters':[EqPredicate(dimension_id='d_site',op='eq',value=StringParam(type='string',value='A'))]})
    result=normalize_rows([g],[d],state.catalog,{'f_site'})
    assert {v.value for v in result[0].values}=={'B','C'}

def test_unknown_domain_complement_rejected(state):
    g=PolicyEntry(actor_id='a',actions=['query'],metric_ids=['m_used'],column_ids=['f_site'],row_filters=[])
    d=g.model_copy(update={'row_filters':[EqPredicate(dimension_id='d_site',op='eq',value=StringParam(type='string',value='A'))]})
    cat=state.catalog.model_copy(update={'dimensions':[x.model_copy(update={'entity_domain':None}) for x in state.catalog.dimensions]})
    with pytest.raises(StateError,match='unsupported_policy'): normalize_rows([g],[d],cat,{'f_site'})

def test_multi_dimension_policy_rejected(state):
    p=lambda d: EqPredicate(dimension_id=d,op='eq',value=StringParam(type='string',value='A'))
    with pytest.raises(StateError,match='unsupported_policy'): row_range([p('d_site'),p('d_day')])

def test_admin_entry_shape_rejected(state):
    p=entries(state);bad=p.grants[0].model_copy(update={'metric_ids':['m_used']})
    assert state.policy([bad]+p.grants[1:]).error.code=='unsupported_policy'

def test_stale_context_after_policy(state):
    ctx=state.ctx('reader_a');p=entries(state)
    assert state.policy([g for g in p.grants if g.actor_id!='reader_a']).kind=='ok'
    assert state.auth.authorize_query(ctx,state.proposal,state.catalog).error.code=='stale_authorization'

def test_fingerprint_order_invariant(state):
    ctx=state.ctx()
    assert query_fingerprint(ctx,'m_used',['f_day','f_used'],[],'query')==query_fingerprint(ctx,'m_used',['f_used','f_day'],[],'query')

def test_fingerprint_changes_for_action(state):
    ctx=state.ctx()
    assert query_fingerprint(ctx,'m_used',['f_used'],[],'query')!=query_fingerprint(ctx,'m_used',['f_used'],[],'read')

def test_fingerprint_changes_for_actor_and_auth(state):
    ctx=state.ctx()
    fp=query_fingerprint(ctx,'m_used',['f_used'],[],'query')
    for changed in [ctx.model_copy(update={'actor_id':'reader_a'}),ctx.model_copy(update={'auth_version':ctx.auth_version+1})]:
        assert fp!=query_fingerprint(changed,'m_used',['f_used'],[],'query')

def test_string_predicate_keeps_sql_text_as_data(state):
    text="A'); DROP TABLE workspaces;--"
    p=EqPredicate(dimension_id='d_site',op='eq',value=StringParam(type='string',value=text))
    assert canonical_json(p.model_dump(mode='json')).find(text.encode())>=0
    assert row_range([p]).values==frozenset([canonical_json({'type':'string','value':text})])


def tiny_catalog(state):
    from openbi.domain.contracts import ContractRecord,CatalogRelease
    from openbi.domain.hashing import content_hash
    from openbi.storage import Artifacts
    used=deepcopy(state.graph['c_used']);rows=deepcopy(used);meter=deepcopy(used)
    rows.update(object_id='c_rows',metric_id='m_rows',family='row_count',expression={'kind':'rows','table_id':'t_energy'},
                unit='rows',null_policy='not_applicable',empty_policy='zero')
    rows['time']['rule']='row_count'
    for op in rows['dimension_ops']:op['operators']=['count']
    meter.update(object_id='c_meter',metric_id='m_meter_end',family='snapshot')
    meter['expression']['field']['column_id']='f_meter';meter['time']['rule']='exact_period_end'
    for op in meter['dimension_ops']:
        op['operators']=['period_end'] if op['dimension_id']==meter['time']['dimension_id'] else ['sum']
    cat=deepcopy(state.graph['cat1']);cat.update(object_id='cat_tiny',release_no=99,contract_ids=['c_used','c_rows','c_meter'],
        metrics=[{'metric_id':'m_used','contract_id':'c_used','label':'用电量'},
                 {'metric_id':'m_rows','contract_id':'c_rows','label':'记录数'},
                 {'metric_id':'m_meter_end','contract_id':'c_meter','label':'期末读数'}])
    cat['content_hash']=content_hash('catalog_release',cat)
    with state.db.transaction() as c:
        a=Artifacts(state.db,c)
        for raw in [rows,meter]:a.put(ContractRecord.model_validate(raw),state.acl)
        a.put(CatalogRelease.model_validate(cat),state.acl)
    return CatalogRelease.model_validate(cat)

def test_tiny_reader_cannot_query_rows_or_meter(state):
    cat=tiny_catalog(state);ctx=state.ctx('reader_a')
    for metric in ['m_rows','m_meter_end']:
        proposal=state.proposal.model_copy(update={'metric_ids':[metric]})
        assert state.auth.authorize_query(ctx,proposal,cat).error.code=='access_denied'

def test_row_count_requires_both_primary_key_columns(state):
    cat=tiny_catalog(state);policy=entries(state);grants=[g for g in policy.grants if g.actor_id!='reader_a']
    grants.append(PolicyEntry(actor_id='reader_a',actions=['query'],metric_ids=['m_rows'],column_ids=['f_day'],row_filters=[]))
    assert state.policy(grants).kind=='ok'
    assert state.auth.authorize_query(state.ctx('reader_a'),state.proposal.model_copy(update={'metric_ids':['m_rows']}),cat).error.code=='access_denied'

def test_reader_ungranted_filter_column_does_not_bypass_deny(state):
    cat=tiny_catalog(state);ctx=state.ctx('reader_a');policy=entries(state)
    from openbi.domain.contracts import RequestProposal
    proposal=state.proposal.model_copy(update={'dimension_ids':['d_site']})
    grant=next(g for g in policy.grants if g.actor_id=='reader_a')
    assert state.policy([g if g.actor_id!='reader_a' else grant.model_copy(update={'column_ids':['f_day','f_used']}) for g in policy.grants]).kind=='ok'
    assert state.auth.authorize_query(state.ctx('reader_a'),proposal,cat).error.code=='access_denied'

def test_authorized_catalog_omits_hidden_metric_names(state):
    cat=tiny_catalog(state)
    result=state.auth.authorized_catalog(state.ctx('reader_a'),cat)
    assert result.kind=='ok',result
    projected=result.value
    assert projected.object_id==cat.object_id and projected.content_hash==cat.content_hash
    assert projected.contract_ids==['c_used'] and projected.allowed_metric_ids==['m_used']
    assert [(m.metric_id,m.label) for m in projected.metrics]==[('m_used','用电量')]
    assert '记录数' not in projected.model_dump_json() and '期末读数' not in projected.model_dump_json()

def test_authorized_catalog_no_visible_metric_is_denied(state):
    cat=tiny_catalog(state);policy=entries(state)
    assert state.policy([g for g in policy.grants if g.actor_id!='reader_a']).kind=='ok'
    assert state.auth.authorized_catalog(state.ctx('reader_a',action='read'),cat).error.code=='access_denied'

def test_authorized_catalog_does_not_accept_caller_renaming(state):
    cat=tiny_catalog(state);metric=cat.metrics[0].model_copy(update={'label':'untrusted label'})
    tampered=cat.model_copy(update={'metrics':[metric,*cat.metrics[1:]]})
    assert state.auth.authorized_catalog(state.ctx('reader_a'),tampered).error.code=='stale_catalog'
