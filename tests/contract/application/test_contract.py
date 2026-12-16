"""Executable contracts for application's implementation boundary."""
import asyncio
import json
from pathlib import Path
import httpx
import pytest
from pydantic import ValidationError, TypeAdapter
from openbi.domain.contracts import RequestSubmission, RequestProposal, ClarificationSet, JobSnapshot
from openbi.domain.hashing import bytes_hash, canonical_json
from openbi.storage.errors import StateError
from openbi.models.compatible_http import strict_json
from openbi.observability.events import event_stream
from openbi.observability.redaction import public_attempt
from openbi.application.jobs import evolve
from application.gateway_spy import GatewaySpy, completion
from application_unit import inputs, generate, clarification
from application_state import harness, proposal_content


def test_request_mode_union():
    with pytest.raises(ValidationError):TypeAdapter(RequestSubmission).validate_python({'mode':'invented'})
    prop,cat,ctx=inputs()
    from openbi.storage.repositories import envelope
    body={**envelope('request_submission','req_test','w_demo'),'mode':'live',
          'payload':{'text':'Synthetic','provider_id':'provider','url':'https://forbidden.invalid'},
          'locale':'zh-CN','output_mode':'number'}
    with pytest.raises(ValidationError):TypeAdapter(RequestSubmission).validate_python(body)


def test_proposal_strict():
    prop,_,_=inputs();body=prop.model_dump(mode='json');body['sql']='SELECT 1'
    with pytest.raises(ValidationError):RequestProposal.model_validate(body)
    assert RequestProposal.model_validate(prop.model_dump(mode='json'))==prop


def test_http_subset():
    prop,_,_=inputs();spy=GatewaySpy([completion(proposal_content(prop))]);value,records=generate(spy)
    sent=spy.sent[0]
    assert sent.method=='POST' and sent.path=='/v1/chat/completions'
    assert set(sent.payload)=={'model','messages','temperature','max_tokens','stream'}
    assert sent.payload['model']=='frozen-model' and sent.payload['stream'] is False
    assert value.metric_ids==prop.metric_ids and records[-1][0].request_hash==sent.request_hash


def test_http_bearer_redacted():
    prop,_,_=inputs();spy=GatewaySpy([completion(proposal_content(prop))]);_,records=generate(spy)
    assert spy.sent[0].bearer_present
    projected=[public_attempt(a).model_dump(mode='json') for a,b in records]
    assert 'synthetic-key' not in json.dumps(projected) and 'messages' not in json.dumps(projected)


def test_http_bad_json():
    for raw in [b'{"a":1,"a":2}',b'{"x":NaN}',b'not json']:
        with pytest.raises((ValueError,StateError)):strict_json(raw)
    spy=GatewaySpy([{'raw':b'{'},{'raw':b'{'}])
    with pytest.raises(StateError,match='invalid_model_output'):generate(spy)
    assert len(spy.sent)==2


def test_http_timeout():
    spy=GatewaySpy([httpx.ReadTimeout('synthetic')])
    with pytest.raises(StateError,match='model_timeout'):generate(spy)
    assert len(spy.sent)==1


def test_http_redirect_denied():
    spy=GatewaySpy([{'status':302,'headers':{'location':'https://forbidden.invalid'}}])
    with pytest.raises(StateError,match='model_unavailable'):generate(spy)
    assert len(spy.sent)==1


def test_clarification_slot_union():
    prop,cat,ctx=inputs();value=clarification(prop,cat,ctx)
    raw=value.model_dump(mode='json');raw['questions'][0]['options'][0]['value']='table'
    with pytest.raises(ValidationError):ClarificationSet.model_validate(raw)
    assert ClarificationSet.model_validate(value.model_dump(mode='json'))==value


def test_event_committed_only(tmp_path):
    with harness(tmp_path) as h:
        job=h.service.submit(h.context,h.submission(),'event_key')
        async def inspect():
            stream=event_stream(h.service,h.context,job.object_id)
            frame=await anext(stream);await stream.aclose();return frame
        frame=asyncio.run(inspect())
        committed=h.service.events(h.context,job.object_id)[1]
        assert frame==b'id: 1\nevent: task\ndata: '+canonical_json(committed[0].model_dump(mode='json'))+b'\n\n'
        assert committed[0].seq==h.service.get(h.context,job.object_id).last_seq==1


def test_attempt_public_projection():
    prop,_,_=inputs();spy=GatewaySpy([completion(proposal_content(prop))]);_,records=generate(spy)
    final=records[-1][0];public=public_attempt(final)
    assert 'request_hash' not in public.model_dump(mode='json')
    assert public.ordinal==final.ordinal and public.outcome==final.outcome


def test_terminal_outputs(tmp_path):
    with harness(tmp_path) as h:
        job=h.service.submit(h.context,h.submission(),'terminal_key')
        terminal=h.service.cancel(h.context,job.object_id,'cancel_key')
        assert terminal.outputs.result_ids==[] and terminal.outputs.version_id is None
        raw=terminal.model_dump(mode='json');raw['outputs']['result_ids']=['forbidden_result']
        from openbi.domain.state_machine import validate_job
        with pytest.raises(ValueError):validate_job(raw)


def test_candidate_portable():
    root=Path(__file__).resolve().parents[3]
    directories=['src/openbi/models','src/openbi/understanding','src/openbi/application',
        'src/openbi/observability','src/openbi/api/requests','tests/unit/application','tests/contract/application',
        'tests/integration/application','tests/fixtures/application','tests/support/application']
    files=[root/'src/openbi/api/app.py',root/'src/openbi/api/__init__.py']
    for directory in directories:files.extend(p for p in (root/directory).rglob('*') if p.is_file() and p.suffix in {'.py','.json','.md'})
    import ast
    from pathlib import PurePosixPath, PureWindowsPath
    # Frozen HTTP suffixes used below a workspace BASE are also URL literals.
    allowed=('/api/', '/session/', '/v1/', '/chat/completions', '/requests', '/jobs/', '/dashboards/',
             '/health', '/ready', '/catalog/', '/sources/')
    for path in files:
        text=path.read_text()
        strings=[n.value for n in ast.walk(ast.parse(text)) if isinstance(n,ast.Constant) and isinstance(n.value,str)] if path.suffix=='.py' else []
        for value in strings:
            if '\n' not in value and len(PurePosixPath(value).parts)>2 and (PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()):
                assert value.startswith(allowed),path.relative_to(root)
