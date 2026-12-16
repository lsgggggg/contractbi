import json
import pytest
from openbi.domain.contracts.roots import Answer
import httpx
from pydantic import TypeAdapter, ValidationError
from openbi.domain.contracts import *
from openbi.storage.repositories import envelope
from openbi.storage.errors import StateError
from openbi.application.jobs import evolve
from openbi.understanding.proposal import ProposalService, scope_check
from openbi.understanding.clarification import apply_answer, stale
from openbi.models.egress import catalog_context
from openbi.models.attempts import budget
from openbi.observability.redaction import safe_error
from application.gateway_spy import GatewaySpy, completion
from application_unit import inputs, gateway, generate, Token, clarification
from application_state import proposal_content, harness


def submission(mode, payload, output='both'):
    return TypeAdapter(RequestSubmission).validate_python({**envelope('request_submission','req_test','w_demo'),
        'mode':mode,'payload':payload,'locale':'zh-CN','output_mode':output})


def test_mode_offline_explicit(record_property):
    prop,cat,ctx=inputs();spy=GatewaySpy([]);service=ProposalService(gateway(spy),{'selected':prop})
    result=service.understand(submission('offline_scenario',{'scenario_id':'selected'}),cat,ctx,'job_test',Token(),lambda a,b:None)
    assert result.time==prop.time and not spy.sent
    record_property('mode','offline_scenario');record_property('actual_model_sends',0)


def test_mode_structured():
    prop,cat,ctx=inputs();spy=GatewaySpy([])
    result=ProposalService(gateway(spy)).understand(submission('structured',{'proposal':prop.model_dump(mode='json')}),
        cat,ctx,'job_test',Token(),lambda a,b:None)
    assert result.metric_ids==prop.metric_ids and result.provenance.parents==['req_test'] and not spy.sent


def test_mode_live_no_key():
    spy=GatewaySpy([])
    with pytest.raises(StateError,match='model_unavailable'):generate(spy,key=None)
    assert spy.sent==[]


def test_provider_frozen():
    prop,cat,ctx=inputs();spy=GatewaySpy([completion(proposal_content(prop))]);model=gateway(spy)
    with pytest.raises(StateError,match='model_unavailable'):
        model.generate('text','unregistered',cat,'job_test',Token(),lambda a,b:None,lambda s:prop)
    assert not spy.sent
    with pytest.raises(ValidationError):
        submission('live',{'text':'text','provider_id':'provider','base_url':'https://unapproved.invalid'})
    model.generate('text','provider',cat,'job_test',Token(),lambda a,b:None,lambda s:prop)
    assert spy.sent[0].payload['model']=='frozen-model' and spy.sent[0].path=='/v1/chat/completions'


def test_no_rows_egress(record_property):
    prop,cat,ctx=inputs();raw=json.loads(catalog_context(cat))
    assert set(raw)=={'catalog_release_id','metrics','dimensions'}
    assert raw['metrics']==[{'metric_id':m.metric_id,'label':m.label} for m in cat.metrics]
    text=catalog_context(cat)
    for forbidden in ['rows','physical_name','column_id','entity_domain','secret_ref','sql_template']:
        assert forbidden not in text
    record_property('egress_fields',list(raw))


def test_no_implicit_retry(record_property):
    spy=GatewaySpy([{'status':503}])
    with pytest.raises(StateError,match='model_unavailable'):generate(spy)
    assert len(spy.sent)==1
    record_property('actual_model_sends',1)


def test_repair_once(record_property):
    prop,_,_=inputs();spy=GatewaySpy([completion('{'),completion(proposal_content(prop))])
    _,records=generate(spy)
    final=[a for a,b in records if a.outcome!='reserved']
    assert [a.purpose for a in final]==['initial','repair']
    assert [a.outcome for a in final]==['failed','succeeded']
    assert [a.request_hash for a in final]==[s.request_hash for s in spy.sent]
    assert len(spy.sent)==2
    record_property('actual_model_sends',2)


def test_repair_disabled():
    spy=GatewaySpy([completion('{')])
    with pytest.raises(StateError,match='invalid_model_output'):generate(spy,attempts=1)
    assert len(spy.sent)==1


def test_request_deadline():
    prop,_,_=inputs();spy=GatewaySpy([completion(proposal_content(prop))],delay=2)
    with pytest.raises(StateError,match='model_timeout'):generate(spy,timeout=1)
    assert len(spy.sent)==1


def test_usage_unknown():
    prop,_,_=inputs();spy=GatewaySpy([completion(proposal_content(prop),usage=False)])
    _,records=generate(spy)
    assert records[-1][1].usage_status=='unknown' and records[-1][1].input_tokens is None
    assert records[-1][0].output_tokens is None


def test_attempt_failed():
    prop,cat,ctx=inputs();spy=GatewaySpy([httpx.ConnectError('synthetic transport failure')]);records=[]
    with pytest.raises(StateError,match='model_unavailable'):
        gateway(spy).generate('text','provider',cat,'job_test',Token(),lambda a,b:records.append((a,b)),lambda s:prop)
    assert records[-1][0].outcome=='failed' and records[-1][0].ended_at
    assert records[-1][1].attempts_used==1 and records[-1][0].request_hash==spy.sent[0].request_hash


def test_output_invalid():
    prop,cat,ctx=inputs();raw=json.loads(proposal_content(prop));raw['sql']='SELECT 1'
    spy=GatewaySpy([completion(json.dumps(raw)),completion(json.dumps(raw))])
    with pytest.raises(StateError,match='invalid_model_output'):generate(spy)
    assert len(spy.sent)==2


def test_proposal_scope():
    prop,cat,ctx=inputs()
    with pytest.raises(StateError,match='access_denied'):scope_check(evolve(prop,metric_ids=['hidden_metric']),cat,ctx)
    raw=json.loads(proposal_content(prop));raw['metric_ids']=[cat.metrics[0].label]
    decoded=ProposalService.decode(json.dumps(raw),cat,ctx)
    assert decoded.metric_ids==[cat.metrics[0].metric_id]
    raw['metric_ids']=['hidden name']
    with pytest.raises(StateError,match='invalid_model_output'):ProposalService.decode(json.dumps(raw),cat,ctx)


def test_clarification_options():
    prop,cat,ctx=inputs();value=clarification(prop,cat,ctx)
    answer=ClarificationAnswer(clarification_id=value.object_id,answers=[Answer(question_id='display_q',option_id='table_option')])
    assert apply_answer(value,answer,prop,cat,ctx).display=='table'
    wrong=evolve(answer,answers=[{'question_id':'display_q','option_id':'invented'}])
    with pytest.raises(StateError,match='invalid_contract'):apply_answer(value,wrong,prop,cat,ctx)


def test_clarification_expired():
    prop,cat,ctx=inputs();value=clarification(prop,cat,ctx,expired=True)
    assert stale(value,cat,ctx)
    answer=ClarificationAnswer(clarification_id=value.object_id,answers=[Answer(question_id='time_q',option_id='time_one')])
    with pytest.raises(StateError,match='clarification_required'):apply_answer(value,answer,prop,cat,ctx)


def test_clarification_changed_scope():
    prop,cat,ctx=inputs();value=clarification(prop,cat,ctx)
    assert stale(value,evolve(cat,object_id='new_catalog'),ctx)
    assert stale(value,cat,evolve(ctx,auth_version=ctx.auth_version+1))


def test_cancel_token(tmp_path):
    from openbi.application.cancellation import JobCancellation
    with harness(tmp_path) as h:
        job=h.service.submit(h.context,h.submission(),'token_key')
        token=JobCancellation(h.state.db,'w_demo',job.object_id)
        assert not token.is_cancelled()
        cancelled=h.service.cancel(h.context,job.object_id,'cancel_key')
        assert cancelled.state=='cancelled' and token.is_cancelled()


def test_error_redaction():
    value=safe_error('model_unavailable',job_id='job_test',stage='understanding').model_dump(mode='json')
    assert set(value)=={'code','retryable','message_key','safe_context'}
    assert value['safe_context']=={'job_id':'job_test','stage':'understanding'}


def test_budget_recomputable(record_property):
    prop,_,_=inputs();spy=GatewaySpy([completion('{'),completion(proposal_content(prop))]);_,records=generate(spy)
    final=[a for a,b in records if a.outcome!='reserved'];receipt=budget(final,2)
    assert receipt==records[-1][1]
    assert (receipt.attempts_used,receipt.input_tokens,receipt.output_tokens)==(2,22,14)
    record_property('budget',receipt.model_dump(mode='json'))


def test_output_mode_preserved():
    prop,_,_=inputs()
    for mode in ['number','dashboard','both']:
        value=submission('structured',{'proposal':prop.model_dump(mode='json')},mode)
        assert value.output_mode==mode
    assert prop.display=='number'
