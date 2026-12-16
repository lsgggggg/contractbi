"""Independent real query orchestration, not a default-composition readiness claim.

execution's fixture supplies the graph, in-memory credentials and snapshot-to-resource
mapping. storage SQLite/policy persistence, the DuckDB file, Planner, Compiler,
QueryExecutor, FactBuilder and workbench presentation are real. Production storage
IngestionRepository/resource mapping remains a separate default-assembly gate.
These four additional nodes do not replace the frozen application implementation cases.
"""
from contextlib import contextmanager
from datetime import date
import json
import shutil
from time import monotonic, sleep

from sqlalchemy import func, select

from execution.fixtures import Fixture, PRODUCT
from openbi.application.query_services import RealQueryServices
from openbi.application.service import QueryServices, RequestService
from openbi.compiler.duckdb import Compiler
from openbi.config.settings import RuntimeSettings
from openbi.connections.resources import ResourceFiles
from openbi.domain.contracts import (
    ClarificationAnswer, DocumentVersion, ExecutionBundle, ExecutionRecord,
    CatalogDraft, ContractRecord, ContentArtifact, EvidenceRecord, ResourceRecord,
    FactSet, GovernedPlan, ID, QueryEvidence, QueryIR, RequestProposal, ResultEnvelope,
    StructuredPayload, StructuredSubmission,
)
from openbi.domain.contracts.roots import Answer
from openbi.execution.runner import QueryExecutor
from openbi.execution.worker import connect
from openbi.facts.build import FactBuilder
from openbi.models.gateway import ModelGateway
from openbi.planning.planner import Planner
from openbi.presentation.bindings import present
from openbi.api.app import ApplicationDependencies, create_app
from openbi.api.query.routes import create_router as query_router
from openbi.api.state.session_routes import COOKIE_NAME
from openbi.application.service import successful
from openbi.workspace import VersionService
from openbi.storage import Artifacts, Jobs
from openbi.storage import models as m
from openbi.storage.repositories import envelope, auxiliary, now
from openbi.domain.hashing import canonical_json, bytes_hash
from openbi.understanding.proposal import ProposalService


onboarding = PRODUCT / 'tests/fixtures/onboarding'
ORACLE = json.loads((onboarding / 'oracle.json').read_text(encoding='utf-8'))


def proposal(question='Q01', **changes):
    supplied = json.loads((onboarding / 'proposals' / (question + '.json')).read_text(encoding='utf-8'))
    # The hand oracle and submitted proposal are independently stored onboarding inputs.
    assert supplied['proposal'] == ORACLE['questions'][question]['proposal']
    return RequestProposal.model_validate({**supplied['proposal'], **changes})


class RealHarness:
    def __init__(self, state):
        self.state = state
        self.context = state.context()
        mapping = state.settings.to_mapping()
        # Fixture.settings originally points at root; the actual storage store is
        # root/state. ResourceFiles must share its canonical root and device.
        mapping['data_dir'] = str(state.db.data_dir)
        mapping['allowed_resource_roots'] = [str(state.root)]
        # Spawn import time is included in execution's real deadline. This explicit
        # test setting tolerates shared host load without adding a query retry.
        mapping['query']['timeout_ms'] = 30000
        self.settings = RuntimeSettings.from_mapping(mapping)
        self.components = []
        self.executors = []
        self.after_execute = None
        self.factory = RealQueryServices(
            state.db, state.auth, self.settings, state.resources,
            ResourceFiles(self.settings), state.root,
            lambda context, job_id, record: self.service.record_execution(context, job_id, record),
        )
        # No offline scenario or model-provider fixture supplies the answer.
        self.proposals = ProposalService(ModelGateway(self.settings.model, lambda _ref: None))
        self.service = RequestService(
            state.db, state.auth, self.settings, self.queries, self.proposals,
        )
        assert self.service.presenter is present
        assert not self.proposals.scenarios and not self.proposals.gateway.configured()

    def queries(self, context, job_id, request_id):
        components = self.factory(context, job_id, request_id)
        self.components.append((job_id, request_id, components))

        def observe_executor(identifier):
            # Observe and return the real executor unchanged; no query result,
            # planner, compiler, driver or FactBuilder is substituted.
            executor = components.executor(identifier)
            self.executors.append(executor)
            if self.after_execute is not None:
                execute = executor.execute

                def observed(*args):
                    value = execute(*args)
                    self.after_execute(identifier, value)
                    return value

                executor.execute = observed
            return executor

        return QueryServices(components.planner, components.compiler,
                             observe_executor, components.facts)

    def submission(self, output, supplied=None):
        return StructuredSubmission(
            **envelope('request_submission', 'client_real_query', 'w_demo'),
            mode='structured', payload=StructuredPayload(proposal=supplied or proposal()),
            locale='zh-CN', output_mode=output,
        )

    def client(self):
        from fastapi import Request
        from fastapi.testclient import TestClient

        def current(request: Request, workspace_id: ID):
            session = self.state.sessions.authenticate(request.cookies.get(COOKIE_NAME, ''))
            return successful(self.state.auth.resolve_access(session, workspace_id, 'read'))

        router = query_router(self.state.db, self.state.auth, current)
        app = create_app(settings=self.settings, dependencies=ApplicationDependencies(
            self.service, self.state.sessions, VersionService(self.state.db, self.state.auth),
            self.service.bindings, query_router=router))
        client = TestClient(app, base_url='http://127.0.0.1:' + str(self.settings.port))
        client.cookies.set(COOKIE_NAME, self.state.sessions.secrets.get(self.state.owner_sid).cookie_token)
        # The fixture already owns service lifetime. HTTP transport evidence here
        # does not claim normal default-process startup or real file credentials.
        return client

    def wait(self, job_id, *, states=('completed', 'failed', 'cancelled', 'interrupted')):
        deadline = monotonic() + 40
        while monotonic() < deadline:
            job = self.service.get(self.context, job_id)
            if job.state in states:
                return job
            sleep(.01)
        raise AssertionError(f'real query job {job_id} did not reach {states}: {job}')

    def submit(self, output):
        job = self.service.submit(self.context, self.submission(output), 'real_query_key')
        final = self.wait(job.object_id)
        assert final.state == 'completed' and final.outcome == 'answered', final.model_dump(mode='json')
        return final


@contextmanager
def real_harness(root):
    state = Fixture(root, case_id='application.independent_real_query')
    harness = None
    try:
        # execution's query-only fixture does not need the publication reference graph.
        # Supply its independently exported draft/contracts/evidence and raw bytes
        # through real storage repositories for the application atomic publication tests.
        source = state.root / 'source.csv'
        shutil.copy2(PRODUCT / 'samples/energy-demo/data-spec/station_day.csv', source)
        source_stat = source.stat()
        resource = ResourceRecord(resource_id=state.graph['connection']['location_ref'],
            workspace_id='w_demo', kind='csv', canonical_path=str(source),
            device_id=str(source_stat.st_dev), file_id=str(source_stat.st_ino),
            content_hash=bytes_hash(source.read_bytes()), registered_by='owner1', registered_at=now(), read_only=True)
        with state.db.transaction() as connection:
            artifacts = Artifacts(state.db, connection)
            artifacts.put(auxiliary(resource, 'resource_record', resource.resource_id, 'w_demo'), state.acl)
            for value in state.graph['contracts']:
                artifacts.put(ContractRecord.model_validate(value), state.acl)
            draft = CatalogDraft.model_validate(state.graph['catalog_draft'])
            artifacts.put(auxiliary(draft, 'catalog_draft', draft.draft_id, 'w_demo'), state.acl)
            for metadata, content in [('evidence_fixture', 'evidence_content'),
                                      ('definition_evidence_fixture', 'catalog_configuration_fixture')]:
                evidence = EvidenceRecord.model_validate(state.graph[metadata]['payload'])
                raw = canonical_json(state.graph[content])
                assert bytes_hash(raw) == evidence.content_hash
                artifacts.put(auxiliary(evidence, 'evidence_record', evidence.evidence_id, 'w_demo'), state.acl)
                artifacts.put_content(auxiliary(ContentArtifact(content_hash=bytes_hash(raw),
                    media_type='application/json'), 'content_artifact', evidence.content_artifact_id, 'w_demo'),
                    raw, state.acl)
        harness = RealHarness(state)
        harness.service.start()
        yield harness
    finally:
        try:
            if harness is not None:
                harness.service.close()
        finally:
            state.db.close()


def check_chain(h, job, expected, record_property):
    assert job.state == 'completed' and job.outcome == 'answered', job
    assert job.error is None and job.clarification_id is None
    assert job.mode == 'structured' and job.budget.attempts_used == 0
    assert job.budget.attempts_reserved == 0 and job.budget.usage_status == 'not_called'
    outputs = job.outputs
    assert outputs.plan_id and outputs.fact_set_id and len(outputs.result_ids) == 1
    assert len(h.executors) == 1
    executor = h.executors[0]
    assert type(executor) is QueryExecutor and executor.job_id == job.object_id
    assert executor.driver_factory is connect and executor.last_child_exit == 0
    assert executor.last_child_pid is not None
    assert executor.last_controls == (False, False, False)
    assert all(job_id == job.object_id and request_id == job.request_id
               for job_id, request_id, _ in h.components)
    components = h.components[-1][2]
    assert type(components.planner) is Planner
    assert type(components.compiler) is Compiler and components.compiler.planner is components.planner
    assert type(components.facts) is FactBuilder
    assert components.planner.request_id == job.request_id

    with h.state.db.transaction(write=False) as connection:
        artifacts = Artifacts(h.state.db, connection)
        plan = artifacts.get('w_demo', 'governed_plan', outputs.plan_id, GovernedPlan)
        result = artifacts.get('w_demo', 'result_envelope', outputs.result_ids[0], ResultEnvelope)
        facts = artifacts.get('w_demo', 'fact_set', outputs.fact_set_id, FactSet)
        query = artifacts.get('w_demo', 'query_ir', result.query_id, QueryIR)
        by_kind = {}
        for kind in ('execution_record', 'query_evidence', 'execution_bundle'):
            identifiers = connection.execute(select(m.artifacts.c.artifact_id).where(
                m.artifacts.c.workspace_id == 'w_demo', m.artifacts.c.kind == kind,
            )).scalars()
            cls = {'execution_record': ExecutionRecord, 'query_evidence': QueryEvidence,
                   'execution_bundle': ExecutionBundle}[kind]
            by_kind[kind] = [artifacts.get('w_demo', kind, identifier, cls) for identifier in identifiers]
        events = Jobs(h.state.db, connection).events('w_demo', job.object_id)
        assert events[-1].seq == job.last_seq and events[-1].state == 'completed'
        assert events[-1].stage == 'terminal' and events[-1].error is None
        assert events[-1].artifact_ref == (outputs.version_id or outputs.fact_set_id)
        terminal_type = DocumentVersion if outputs.version_id else FactSet
        terminal_kind = 'document_version' if outputs.version_id else 'fact_set'
        assert artifacts.get('w_demo', terminal_kind, events[-1].artifact_ref,
                             terminal_type).object_id == events[-1].artifact_ref
        if job.output_mode == 'number':
            assert outputs.document_id is None and outputs.version_id is None and outputs.run_binding_id is None
            assert connection.execute(select(func.count()).select_from(m.document_versions)).scalar() == 0
            assert connection.execute(select(func.count()).select_from(m.dashboards)).scalar() == 0

    assert plan.request_id == job.request_id and plan.object_id == query.plan_id
    assert plan.query_ids == [query.object_id] and result.query_id == query.object_id
    assert result.rows == expected['expected_rows']
    assert result.row_count == len(expected['expected_rows'])
    assert [column.model_dump(mode='json') for column in result.columns] == expected['expected_columns']
    assert result.completeness.model_dump(mode='json') == expected['completeness']
    assert [cell.model_dump(mode='json') for cell in result.cell_quality] == expected['cell_quality']
    assert facts.result_id == result.object_id and facts.completeness == result.completeness
    assert len(facts.facts) == 1
    fact = facts.facts[0]
    assert fact.kind == 'scalar' and fact.row_index == 0 and fact.field_id == 'value'
    assert fact.value == expected['expected_rows'][0][0] and fact.unit == result.columns[0].unit
    records = by_kind['execution_record']
    assert len(records) == 2 and {record.state for record in records} == {'running', 'completed'}
    assert all(record.job_id == job.object_id and record.query_id == query.object_id
               and record.plan_id == plan.object_id and record.execution_id == result.execution_id
               for record in records)
    running = next(record for record in records if record.state == 'running')
    completed = next(record for record in records if record.state == 'completed')
    assert running.result_id is None and completed.result_id == result.object_id
    assert completed.error is None and completed.materialized_rows == result.row_count
    assert len(by_kind['query_evidence']) == len(by_kind['execution_bundle']) == 1
    evidence, bundle = by_kind['query_evidence'][0], by_kind['execution_bundle'][0]
    assert evidence.query_id == bundle.query_id == query.object_id
    assert evidence.plan_id == bundle.plan_id == plan.object_id
    assert evidence.pins == bundle.pins == plan.pins == result.pins == completed.pins
    assert evidence.ast_hash == bundle.ast_hash
    assert evidence.redacted and evidence.sql_template is None
    assert evidence.parameter_names == [parameter.name for parameter in bundle.parameters]
    assert evidence.explanation_codes == ['count_rows' if query.operator == 'count' else 'sum_confirmed_flow']
    assert components.compiler._programs[bundle.object_id][0] == bundle

    client = h.client()
    try:
        for path, value in [('results', result), ('facts', facts), ('query-evidence', evidence)]:
            response = client.get('/api/v1/workspaces/w_demo/' + path + '/' + value.object_id)
            assert response.status_code == 200, response.text
            assert response.json() == value.model_dump(mode='json')
        assert client.get('/api/v1/workspaces/w_demo/jobs/' + job.object_id).json() == job.model_dump(mode='json')
        client.cookies.set(COOKIE_NAME, h.state.sessions.secrets.get(h.state.reader_sid).cookie_token)
        assert client.get('/api/v1/workspaces/w_demo/results/' + result.object_id).status_code == 404
        assert client.get('/api/v1/workspaces/w_demo/jobs/' + job.object_id).status_code == 404
    finally:
        client.close()

    if job.output_mode != 'number':
        assert outputs.document_id and outputs.version_id and outputs.run_binding_id
        view = h.service.bindings.read_view(outputs.document_id, h.context)
        assert view.kind == 'ok', view
        view = view.value
        assert view.refresh.state == 'ready'
        assert view.version.object_id == outputs.version_id
        assert view.version.document_snapshot.object_id == outputs.document_id
        assert view.binding.binding_id == outputs.run_binding_id and view.binding.job_id == job.object_id
        assert view.results == [result] and view.facts == [facts]
        assert [item.object_id for item in view.evidence] == [evidence.object_id]
        assert len(view.binding.entries) == len(view.version.document_snapshot.widgets) == 1
        entry = view.binding.entries[0]
        assert entry.plan_id == plan.object_id and entry.query_id == query.object_id
        assert entry.execution_id == result.execution_id and entry.result_id == result.object_id
        assert entry.fact_set_id == facts.object_id and entry.evidence_id == evidence.object_id

    record_property('real_chain', {
        'scope': 'independent real query orchestration; graph/credentials/resource mapping are fixtures',
        'default_assembly_app_ready_claim': False,
        'oracle_rows': expected['expected_rows'], 'rows': result.rows,
        'facts': [item.model_dump(mode='json') for item in facts.facts],
        'output_mode': job.output_mode, 'job_id': job.object_id, 'request_id': job.request_id,
        'planner_request_id': components.planner.request_id,
        'plan_id': plan.object_id, 'query_id': query.object_id,
        'execution_id': completed.execution_id, 'result_id': result.object_id,
        'fact_set_id': facts.object_id, 'evidence_id': evidence.object_id,
        'execution_bundle_id': bundle.object_id,
        'execution': [{'state': item.state, 'job_id': item.job_id,
                       'result_id': item.result_id} for item in records],
        'duckdb_controls': list(executor.last_controls),
        'duckdb_child_pid': executor.last_child_pid, 'duckdb_child_exit': executor.last_child_exit,
        'document_id': outputs.document_id, 'version_id': outputs.version_id,
        'run_binding_id': outputs.run_binding_id, 'terminal_artifact_ref': events[-1].artifact_ref,
    })
    return query


def test_number(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        job = h.submit('number')
        check_chain(h, job, ORACLE['questions']['Q01'], record_property)
        assert len(h.components) == 1


def test_dashboard(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        job = h.submit('dashboard')
        check_chain(h, job, ORACLE['questions']['Q01'], record_property)
        assert len(h.components) == 1


def test_both(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        job = h.submit('both')
        check_chain(h, job, ORACLE['questions']['Q01'], record_property)
        assert len(h.components) == 1


def test_clarification_real(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        # COUNT on the real row-count contract returns scalar 0 for empty input;
        # SUM would return NULL with no Fact and must not be relabelled as zero.
        missing_time = proposal('Q06', time=None)
        accepted = h.service.submit(h.context, h.submission('number', missing_time), 'real_clarification')
        waiting = h.wait(accepted.object_id, states=('waiting_clarification', 'failed', 'completed'))
        assert waiting.state == 'waiting_clarification' and waiting.outcome == 'clarification', waiting
        assert not waiting.outputs.result_ids and not h.executors
        clarification = h.service.clarification(h.context, waiting.object_id)
        client = h.client()
        try:
            response = client.get('/api/v1/workspaces/w_demo/jobs/' + waiting.object_id +
                                  '/clarifications/' + waiting.clarification_id)
            assert response.status_code == 200, response.text
            assert response.json() == clarification.model_dump(mode='json')
        finally:
            client.close()
        assert clarification.object_id == waiting.clarification_id
        assert clarification.request_id == waiting.request_id
        assert len(clarification.questions) == 1
        question = clarification.questions[0]
        assert question.slot == 'time' and question.options
        option = next(item for item in question.options if item.label == 'today')
        assert option.value.start == option.value.end == date.today().isoformat()
        assert option.value.start > ORACLE['questions']['Q06']['proposal']['time']['end']
        with h.state.db.transaction(write=False) as connection:
            events = Jobs(h.state.db, connection).events('w_demo', waiting.object_id)
        assert events[-1].kind == 'clarification' and events[-1].artifact_ref == clarification.object_id
        h.service.answer(h.context, waiting.object_id, ClarificationAnswer(
            clarification_id=clarification.object_id,
            answers=[Answer(question_id=question.question_id, option_id=option.option_id)],
        ), 'real_clarification_answer')
        final = h.wait(waiting.object_id)
        assert final.object_id == waiting.object_id and final.request_id == waiting.request_id
        expected = {
            'expected_rows': [[0]],
            'expected_columns': ORACLE['questions']['Q06']['expected_columns'],
            'completeness': {'status': 'empty', 'expected_entities': None,
                             'observed_entities': None, 'missing_cells': 0, 'reason_code': 'empty_input'},
            'cell_quality': [{'row_index': 0, 'field_id': 'value', 'status': 'complete'}],
        }
        query = check_chain(h, final, expected, record_property)
        assert query.time == option.value and query.metric_id == 'm_rows' and query.operator == 'count'
        assert len(h.components) == 2
