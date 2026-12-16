"""Real execution query output persisted through storage artifacts and job transitions."""
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from openbi.api.query.routes import create_router
from openbi.api.state.session_routes import COOKIE_NAME
from openbi.domain.contracts import (
    BudgetReceipt, ID, JobSnapshot, OutputRefs, RequestProposal, TaskEvent, TYPES,
)
from openbi.facts.build import FactBuilder
from openbi.storage.errors import StateError
from openbi.storage.repositories import Artifacts, Jobs, auxiliary, envelope, now
from .fixtures import Fixture


def client_for(fixture, *, fixed_context=False):
    def access(request: Request, workspace_id: ID):
        sid = fixture.sessions.authenticate(request.cookies.get(COOKIE_NAME, ''))
        answer = fixture.auth.resolve_access(sid, 'w_demo' if fixed_context else workspace_id, 'read')
        if answer.kind != 'ok':
            raise StateError(answer.error.code, object_lookup=True)
        return answer.value

    app = FastAPI()
    app.include_router(create_router(fixture.db, fixture.auth, access))
    client = TestClient(app)
    client.cookies.set(COOKIE_NAME, fixture.sessions.secrets.get(fixture.owner_sid).cookie_token)
    return app, client


def publish(fixture: Fixture, proposal: RequestProposal):
    planned, compiled, context = fixture.prepare(proposal)
    assert planned.kind == compiled.kind == 'ok'
    executed = fixture.executor.execute(compiled.value.bundle, context, fixture.token)
    assert executed.kind == 'ok', executed
    result, record = executed.value.result, executed.value.record
    facts = FactBuilder().build_facts(result)
    assert facts.kind == 'ok', facts
    plan = planned.value.plan
    request = TYPES['RequestSubmission'].validate_python({
        **envelope('request_submission', plan.request_id, context.workspace_id),
        'locale': 'zh-CN', 'output_mode': 'number', 'mode': 'structured',
        'payload': {'proposal': proposal.model_dump(mode='json')},
    })
    empty = OutputRefs(plan_id=None, result_ids=[], fact_set_id=None,
                       document_id=None, version_id=None, run_binding_id=None)
    budget = BudgetReceipt(attempts_reserved=0, attempts_used=0, input_tokens=None,
                           output_tokens=None, usage_status='not_called')
    created = JobSnapshot(**envelope('job_snapshot', record.job_id, context.workspace_id),
        request_id=request.object_id, state='created', outcome=None, mode='structured',
        output_mode='number', outputs=empty, clarification_id=None, error=None, budget=budget, last_seq=0)
    running = JobSnapshot.model_validate({**created.model_dump(mode='json'), 'state': 'running', 'last_seq': 1})
    terminal = JobSnapshot.model_validate({**running.model_dump(mode='json'), 'state': 'completed',
        'outcome': 'answered', 'last_seq': 2, 'outputs': OutputRefs(plan_id=plan.object_id,
            result_ids=[result.object_id], fact_set_id=facts.value.object_id, document_id=None,
            version_id=None, run_binding_id=None).model_dump(mode='json')})
    # Exercise the public projection even when storage retains an internal SQL template.
    internal_evidence = type(compiled.value.evidence).model_validate({
        **compiled.value.evidence.model_dump(mode='json'),
        'sql_template': compiled.value.bundle.sql_template})
    with fixture.db.transaction() as transaction:
        artifacts = Artifacts(fixture.db, transaction)
        # Authorizer already persisted context with its own immutable ACL.
        for value in (request, proposal, plan, *planned.value.queries, internal_evidence,
                      result, facts.value, auxiliary(record, 'execution_record', record.execution_id, context.workspace_id)):
            artifacts.put(value, fixture.acl)
        jobs = Jobs(fixture.db, transaction)
        jobs.create(created, context.actor_id, fixture.acl)
        for snapshot, stage in ((running, 'executing'), (terminal, 'terminal')):
            jobs.advance(snapshot, TaskEvent(**envelope('task_event', 'event_route_' + str(snapshot.last_seq),
                context.workspace_id), job_id=record.job_id, request_id=request.object_id,
                seq=snapshot.last_seq, stage=stage, kind='state_changed', state=snapshot.state,
                artifact_ref=None, error=None, occurred_at=now()))
    return {'result_read': result, 'facts_read': facts.value, 'query_evidence_read': compiled.value.evidence}
