"""E5 owner routes with real storage/execution/workbench; no default-startup claim.

The initial graph, in-memory credentials and snapshot/resource mapping are
declared RealHarness fixtures. Only the partial-consumption case adds a typed
two-question service-input fixture: the production execution planner emits time only.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from tests.integration.application.test_real_query import real_harness, proposal
from openbi.application.jobs import evolve
from openbi.compiler.duckdb import Compiler
from openbi.domain.contracts import (ClarificationAnswer, ClarificationSet, DisplayQuestion, DisplayOption,
    PolicyPublishInput, PolicyRelease, RequestProposal, ResultEnvelope, WorkspaceCreateInput)
from openbi.domain.contracts.roots import Answer
from openbi.domain.hashing import content_hash
from openbi.execution.runner import QueryExecutor
from openbi.execution.worker import connect
from openbi.facts.build import FactBuilder
from openbi.planning.planner import Planner
from openbi.storage import Artifacts, Jobs
from openbi.storage.errors import StateError
from openbi.storage.repositories import new_id
from openbi.workspace import WorkspaceService


PATH = '/api/v1/workspaces/{workspace_id}/jobs/{id}/clarifications/{clarification_id}'


def url(job, clarification, workspace='w_demo'):
    return PATH.format(workspace_id=workspace, id=job.object_id, clarification_id=clarification.object_id)


@contextmanager
def client_for(h):
    # RealHarness already started the service and owns its lifetime. Its client
    # mounts the real owner request/query routers without entering app lifespan.
    client = h.client()
    try:
        yield client
    finally:
        client.close()


def issue(h, *, key='clarification_read_key'):
    supplied = proposal('Q06', time=None)
    job = h.service.submit(h.context, h.submission('number', supplied=supplied), key)
    job = h.wait(job.object_id, states=('waiting_clarification', 'failed', 'completed'))
    assert job.state == 'waiting_clarification', job
    with h.state.db.transaction(write=False) as connection:
        value = Artifacts(h.state.db, connection).get('w_demo', 'clarification_set',
                                                     job.clarification_id, ClarificationSet)
    return job, value


def evidence(h, record_property, *, two_question_fixture=False):
    for _, _, components in h.components:
        assert type(components.planner) is Planner
        assert type(components.compiler) is Compiler
        assert type(components.facts) is FactBuilder
    for executor in h.executors:
        assert type(executor) is QueryExecutor and executor.driver_factory is connect
        assert executor.last_child_exit == 0
    record_property('e5_runtime_dependencies', {
        'persistence_authorization': 'real storage Database/SessionService/Authorizer/PolicyService',
        'query_pipeline': 'real execution Planner/Compiler/QueryExecutor/DuckDB/FactBuilder',
        'presentation': 'real workbench presenter wired; number-only cases do not invoke it',
        'transport': 'actual owner request/query routers via in-process TestClient',
        'default_assembly_app_ready_claim': False,
        'fixtures': ['initial confirmed graph', 'in-memory synthetic credentials',
                     'snapshot-to-resource mapping', 'independently supplied Q06 proposal'],
        'two_question_service_input_fixture': two_question_fixture,
        'two_question_source': ('typed time+DisplayQuestion input issued by RequestService._wait; '
            'not automatically produced by execution Planner') if two_question_fixture else None,
        'real_query_component_sets': len(h.components), 'real_executions': len(h.executors),
        'duckdb_child_exits': [executor.last_child_exit for executor in h.executors],
    })


def completed_count(h, job):
    assert job.state == 'completed' and job.outcome == 'answered' and job.clarification_id is None, job
    with h.state.db.transaction(write=False) as connection:
        result = Artifacts(h.state.db, connection).get('w_demo', 'result_envelope',
                                                      job.outputs.result_ids[0], ResultEnvelope)
    assert result.rows == [[0]] and result.completeness.status == 'empty'
    assert len(h.executors) == 1
    assert h.executors[0].last_child_exit == 0
    return result


def choice(value, index=0, *, question=0):
    issued = value.questions[question]
    return ClarificationAnswer(clarification_id=value.object_id,
        answers=[Answer(question_id=issued.question_id, option_id=issued.options[index].option_id)])


def test_get_returns_issued_set_without_csrf_or_origin(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        job, value = issue(h)
        with h.state.db.transaction(write=False) as connection:
            original = dict(Artifacts(h.state.db, connection).row('w_demo', 'clarification_set', value.object_id))
            events = Jobs(h.state.db, connection).events('w_demo', job.object_id)
        response = client.get(url(job, value))
        assert response.status_code == 200, response.text
        assert response.json() == value.model_dump(mode='json')
        assert response.headers['cache-control'] == 'no-store'
        assert len(response.json()['questions'][0]['options']) == 1
        assert response.json()['questions'][0]['options'][0]['label'] == 'today'
        with h.state.db.transaction(write=False) as connection:
            assert dict(Artifacts(h.state.db, connection).row('w_demo', 'clarification_set', value.object_id)) == original
            assert Jobs(h.state.db, connection).events('w_demo', job.object_id) == events
        assert not h.executors and job.budget.attempts_used == 0
        evidence(h, record_property)


def test_get_rejects_other_job_missing_set_and_workspace(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        first, value = issue(h)
        second, other = issue(h, key='other_read_key')
        created = WorkspaceService(h.state.db, 'owner1').create_workspace(WorkspaceCreateInput(workspace_id='w_other',
            label='Synthetic other workspace', kind='synthetic_demo'), 'owner1')
        assert created.kind == 'ok', created
        probes = [url(first, other), url(second, value), url(first, evolve(value, object_id='absent_set')),
                  url(evolve(first, object_id='absent_job'), value), url(first, value, workspace='w_other'),
                  url(first, value, workspace='absent_workspace')]
        for target in probes:
            response = client.get(target)
            assert response.status_code == 404, response.text
            assert response.json()['error']['code'] == 'access_denied'
            assert 'questions' not in response.json()
        evidence(h, record_property)


def test_get_rejects_unissued_set_with_matching_request_id(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        job, value = issue(h)
        unissued = evolve(value, object_id=new_id('clar'))
        with h.state.db.transaction() as connection:
            Artifacts(h.state.db, connection).put(unissued, h.service.shell_acl(h.context))
        response = client.get(url(job, unissued))
        assert response.status_code == 404 and response.json()['error']['code'] == 'access_denied'
        evidence(h, record_property)


def test_get_requires_actual_job_owner_and_session(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        job, value = issue(h)
        client.cookies.set('openbi_session', h.state.sessions.secrets.get(h.state.reader_sid).cookie_token)
        response = client.get(url(job, value))
        assert response.status_code == 404 and response.json()['error']['code'] == 'access_denied'
        client.cookies.clear()
        response = client.get(url(job, value))
        assert response.status_code == 404 and response.json()['error']['code'] == 'access_denied'
        evidence(h, record_property)


def test_get_rechecks_current_authorization(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        job, value = issue(h)
        admin = h.state.auth.resolve_access(h.state.owner_sid, 'w_demo', 'admin')
        assert admin.kind == 'ok', admin
        with h.state.db.transaction(write=False) as connection:
            previous = h.state.auth.policy(connection, 'w_demo')
        changed = deepcopy(previous.model_dump(mode='json'))
        changed.update(object_id=new_id('policy'), version=previous.version + 1)
        changed['denies'].append({'actor_id':'owner1', 'metric_ids':['m_rows'], 'column_ids':[],
                                 'row_filters':[], 'actions':['query', 'read']})
        changed['content_hash'] = content_hash('policy_release', changed)
        receipt = h.state.policies.publish_policy(PolicyPublishInput(base_policy_version=previous.version,
            policy=PolicyRelease.model_validate(changed)), admin.value)
        assert receipt.kind == 'ok', receipt
        credentials = h.state.sessions.secrets.get(h.state.owner_sid)
        assert h.state.sessions.authenticate(credentials.cookie_token) == h.state.owner_sid
        fresh = h.state.auth.resolve_access(h.state.owner_sid, 'w_demo', 'query')
        assert fresh.kind == 'ok' and fresh.value.auth_version > value.auth_version, fresh
        response = client.get(url(job, value))
        assert response.status_code == 409 and response.json()['error']['code'] == 'stale_authorization'
        with pytest.raises(StateError, match='stale_authorization'):
            h.service.clarification(h.context, job.object_id, value.object_id)
        evidence(h, record_property)


def test_get_answered_history_preserves_issued_artifact(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        job, value = issue(h)
        answer = choice(value)
        h.service.answer(h.context, job.object_id, answer, 'read_answer_key')
        final = h.wait(job.object_id, states=('completed', 'failed'))
        result = completed_count(h, final)
        response = client.get(url(job, value))
        expected = value.model_dump(mode='json')
        expected['answered'] = [item.model_dump(mode='json') for item in answer.answers]
        assert response.status_code == 200 and response.json() == expected
        with h.state.db.transaction(write=False) as connection:
            assert Artifacts(h.state.db, connection).get('w_demo', 'clarification_set',
                                                        value.object_id, ClarificationSet) == value
        record_property('answered_result', {'rows':result.rows, 'result_id':result.object_id})
        evidence(h, record_property)


def test_get_partial_consumption_combines_prior_answers(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        job, emitted = issue(h)
        # The real execution planner above emits time only. This extra display question
        # is an explicit typed service-input fixture, not a substituted planner.
        display = DisplayQuestion(question_id=new_id('question'), slot='display', message_key='choose_display',
            options=[DisplayOption(option_id=new_id('option'), label='Fixture number', value='number'),
                     DisplayOption(option_id=new_id('option'), label='Fixture table', value='table')])
        with h.state.db.transaction(write=False) as connection:
            supplied = Artifacts(h.state.db, connection).get('w_demo', 'request_proposal',
                                                            emitted.provenance.parents[0], RequestProposal)
        _, catalog, _ = h.service._catalog(h.context)
        job = h.service._wait(h.context, job.object_id, supplied, catalog,
                              evolve(emitted, questions=[*emitted.questions, display]))
        first = h.service.clarification(h.context, job.object_id, job.clarification_id)
        first_answer = choice(first)
        pending = h.service.answer(h.context, job.object_id, first_answer, 'partial_read_key')
        assert pending.state == 'waiting_clarification' and pending.clarification_id != first.object_id
        with h.state.db.transaction(write=False) as connection:
            second = Artifacts(h.state.db, connection).get('w_demo', 'clarification_set',
                                                          pending.clarification_id, ClarificationSet)
        second_answer = choice(second, question=1)
        h.service.answer(h.context, job.object_id, second_answer, 'complete_read_key')
        final = h.wait(job.object_id, states=('completed', 'failed'))
        result = completed_count(h, final)
        first_read, second_read = client.get(url(job, first)), client.get(url(job, second))
        assert first_read.status_code == second_read.status_code == 200
        assert first_read.json()['answered'] == first_answer.model_dump(mode='json')['answers']
        assert second_read.json()['answered'] == [*first_answer.model_dump(mode='json')['answers'],
                                                 *second_answer.model_dump(mode='json')['answers']]
        assert first_read.json()['object_id'] == first.object_id and second_read.json()['object_id'] == second.object_id
        record_property('partial_result', {'rows':result.rows, 'result_id':result.object_id,
            'production_time_set_id':emitted.object_id, 'fixture_two_question_set_id':first.object_id})
        evidence(h, record_property, two_question_fixture=True)


def test_get_expired_and_reissued_sets_remain_readable(tmp_path, monkeypatch, record_property):
    import openbi.understanding.clarification as clarification_module
    expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat().replace('+00:00', 'Z')
    monkeypatch.setattr(clarification_module, 'expires', lambda: expired)
    with real_harness(tmp_path) as h, client_for(h) as client:
        job, value = issue(h)
        response = client.get(url(job, value))
        assert response.status_code == 200 and response.json() == value.model_dump(mode='json')
        updated = h.service.answer(h.context, job.object_id, choice(value), 'expired_read_key')
        assert updated.state == 'waiting_clarification' and updated.clarification_id != value.object_id
        response = client.get(url(job, value))
        assert response.status_code == 200 and response.json()['answered'] == []
        reissued = h.service.clarification(h.context, job.object_id, updated.clarification_id)
        response = client.get(url(job, reissued))
        assert response.status_code == 200 and response.json() == reissued.model_dump(mode='json')
        assert not h.executors
        record_property('expiry_control', {'issued_expires_at':expired,
            'ttl_override':'understanding.clarification.expires test control',
            'expired_answer_behavior':'reissue IDs; no query execution'})
        evidence(h, record_property)


def test_get_openapi_matches_r7_operation_metadata(tmp_path, record_property):
    with real_harness(tmp_path) as h, client_for(h) as client:
        operation = client.app.openapi()['paths'][PATH]['get']
        document = json.loads((Path(__file__).resolve().parents[3] / 'contracts/http/operations.json').read_text())
        registered = next(row for row in document['operations'] if row['operation_id'] == 'job_clarification_read')
        assert operation['operationId'] == registered['operation_id']
        assert operation['responses']['200']['content']['application/json']['schema'] == {'$ref':'#/components/schemas/ClarificationSet'}
        assert set(operation['responses']) == {'200', *map(str, registered['error_statuses'])}
        assert [parameter['name'] for parameter in operation['parameters']] == registered['path_parameters']
        assert all(parameter['required'] and parameter['in'] == 'path' for parameter in operation['parameters'])
        assert operation['x-openbi-auth'] == registered['auth']
        assert operation['x-openbi-owner'] == registered['owner']
        assert operation['x-openbi-privacy'] == registered['privacy']
        assert 'requestBody' not in operation and registered['idempotency'] is None
        evidence(h, record_property)
