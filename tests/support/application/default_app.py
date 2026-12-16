"""Native default-app consumers; no injected graph, permissions or credentials.

runtime owns the isolated lease and normal server lifecycle. Each caller retains a
private external lease capability before creating runtime state. Driver and
publication observations wrap the real methods and never manufacture results.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from runtime.server import server
from openbi.api.app import create_app
from openbi.application.query_services import RealQueryServices
from openbi.application.service import successful
from openbi.config.settings import RuntimeSettings
from openbi.compiler.duckdb import Compiler
from openbi.domain.contracts import (
    DashboardReadView, ExecutionRecord, FactSet, JobSnapshot, RequestProposal,
    ResultEnvelope, StructuredPayload, StructuredSubmission,
)
from openbi.domain.hashing import bytes_hash, canonical_json
from openbi.execution.runner import QueryExecutor
from openbi.policy.identity import PermissionGate
from openbi.policy.session import FileSecretStore, SessionCredentials
from openbi.planning.planner import Planner
from openbi.presentation.bindings import present
from openbi.runtime.admin_cli import validate_reply
from openbi.runtime.isolated import footprint, lease
from openbi.runtime.lifecycle import STARTUP_TIMEOUT_SECONDS, default_argv, socket_identity, write_private
from openbi.runtime.preflight import permission_evidence
from openbi.runtime.processes import command_line, identity
from openbi.storage import Artifacts, Jobs
from openbi.storage import models as m
from openbi.storage.ingestion import analysis_key, import_key
from openbi.storage.repositories import envelope

PRODUCT = Path(__file__).resolve().parents[3]
BASE = '/api/v1/workspaces/w_demo'
LOCAL_BUDGET = 20_000_000
ORACLE = json.loads((PRODUCT / 'tests/fixtures/onboarding/oracle.json').read_text())['questions']['Q01']
OUTPUT_KINDS = (
    'governed_plan', 'query_ir', 'execution_bundle', 'query_evidence',
    'result_envelope', 'fact_set', 'document_version', 'query_recipe', 'run_binding',
)


def wait_for(predicate, description, timeout=45):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = predicate()
        if value:
            return value
        sleep(.02)
    raise AssertionError('timed out waiting for ' + description)


def pid_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@dataclass
class RuntimeData:
    lease: object
    settings: RuntimeSettings
    observations: dict

    @property
    def path(self):
        return self.lease.path

    @property
    def url(self):
        return 'http://127.0.0.1:' + str(self.settings.port)

    def check(self):
        proof = self.lease.check()
        used = footprint(self.path)
        assert used <= LOCAL_BUDGET, 'per-case runtime allocation exceeds declared budget'
        self.observations['runtime_peak_observed_bytes'] = max(
            used, self.observations.get('runtime_peak_observed_bytes', 0))
        return proof


@contextmanager
def runtime_data(case, external, *, timeout_ms=30000):
    external = Path(external).resolve()
    # The shipped tiny files, SQLite/artifacts and private query scratch share a
    # conservative 20 MB reservation; query spill has an explicit 16 MiB cap.
    # Construction logs, pytest temporaries and evidence stay external.
    source_bytes = sum(p.stat().st_size for p in (PRODUCT / 'samples/energy-demo').rglob('*') if p.is_file())
    assert source_bytes * 10 + 5_000_000 < LOCAL_BUDGET
    with lease() as owned:
        assert not external.is_relative_to(owned.root)
        proof = owned.check()
        assert proof['maximum_bytes'] - proof['used_bytes'] >= LOCAL_BUDGET
        capability = canonical_json(owned.capability())
        filename = external / (case + '-lease-capability.json')
        # Capability contains only recovery identities/paths, never credentials.
        write_private(filename, owned.capability())
        assert filename.stat().st_mode & 0o077 == 0
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        mapping = RuntimeSettings.defaults(str(owned.path), [str(owned.path)]).to_mapping()
        mapping['port'] = port
        mapping['query'].update(timeout_ms=timeout_ms, threads=1, temp_mib=16)
        runtime = RuntimeData(owned, RuntimeSettings.from_mapping(mapping), {
            'default_assembly': True, 'injected_application_dependencies': False,
            'native_permission_evidence': proof['permission_evidence'],
            'lease_capability_hash': bytes_hash(capability), 'declared_runtime_budget_bytes': LOCAL_BUDGET,
            'shipped_input_bytes': source_bytes, 'query_temp_mib': 16,
            'runtime_peak_observed_bytes': 0,
        })
        runtime.check()
        # The source checkpoint precedes C2's installed wheel. Give only the
        # real production source root to normal runtime/IPC children; this does
        # not inject an app factory, graph or credential implementation.
        inherited_path = os.environ.get('PYTHONPATH')
        os.environ['PYTHONPATH'] = str(PRODUCT / 'src')
        try:
            yield runtime
        finally:
            if inherited_path is None:
                os.environ.pop('PYTHONPATH', None)
            else:
                os.environ['PYTHONPATH'] = inherited_path
            log = owned.path / 'server.log'
            if log.is_file():
                target = external / (case + '-server.log')
                target.write_bytes(log.read_bytes())
                target.chmod(0o600)
            runtime.check()
        path = owned.path
    assert not path.exists()
    runtime.observations['lease_cleaned'] = True


def private_credentials(data_dir):
    directory = Path(data_dir) / 'secrets'
    PermissionGate().require(directory)
    metadata = directory / 'installation.json'
    assert metadata.resolve() == metadata and metadata.stat().st_mode & 0o077 == 0
    assert PermissionGate.acl_state(metadata)['status'] == 'empty'
    reference = json.loads(metadata.read_text())['admin_session_ref']
    path = directory / (reference + '.json')
    assert path.resolve() == path and path.stat().st_uid == os.geteuid()
    assert path.stat().st_mode & 0o077 == 0 and PermissionGate.acl_state(path)['status'] == 'empty'
    return SessionCredentials(**json.loads(path.read_text()))


def authenticate(client, credentials, url):
    client.cookies.set('openbi_session', credentials.cookie_token)
    client.headers.update({'Origin': url, 'X-CSRF-Token': credentials.csrf_token})


@contextmanager
def normal_server(runtime):
    # Both non-default fixture arguments are essential: its defaults are typed
    # service/synthetic permission evidence and cannot satisfy app-ready.
    with server(runtime.settings, argv_factory=default_argv,
                permission_gate=permission_evidence, timeout=STARTUP_TIMEOUT_SECONDS) as receipt:
        stamp = identity(receipt.pid)
        command = command_line(receipt.pid)
        assert stamp and 'openbi.runtime.server' in command and 'typed_server' not in command
        reference_file = runtime.path / 'secrets/bootstrap-reference.json'
        assert reference_file.resolve() == reference_file and reference_file.stat().st_uid == os.geteuid()
        assert reference_file.stat().st_mode & 0o077 == 0 and PermissionGate.acl_state(reference_file)['status'] == 'empty'
        reference = json.loads(reference_file.read_text())
        assert reference == {'bootstrap_file_ref': receipt.bootstrap_file_ref, 'instance_id': receipt.instance_id}
        runtime.observations['bootstrap_ref_binding_matches'] = True
        runtime.check()
        with httpx.Client(base_url=receipt.url, trust_env=False, timeout=10) as client:
            authenticate(client, private_credentials(runtime.path), runtime.url)
            yield receipt, client
    wait_for(lambda: not identity(receipt.pid), 'normal runtime process exit', timeout=10)
    assert socket_identity(runtime.path) is None
    runtime.check()


@dataclass
class LocalApp:
    app: object
    client: object
    installation: object
    runtime: RuntimeData

    @property
    def service(self):
        return self.app.state.services.requests

    def context(self, action='query'):
        return successful(self.installation.auth.resolve_access(
            self.installation.admin_ref, 'w_demo', action))


@contextmanager
def local_app(runtime):
    app = create_app(settings=runtime.settings, instance_nonce=uuid4().hex)
    installation = app.state.installation
    assert type(installation.secrets) is FileSecretStore
    assert type(app.state.services.requests.queries) is RealQueryServices
    assert app.state.services.requests.presenter is present
    try:
        with TestClient(app, base_url=runtime.url) as client:
            assert client.get('/health/ready').status_code == 200
            authenticate(client, installation.secrets.get(installation.admin_ref), runtime.url)
            runtime.check()
            yield LocalApp(app, client, installation, runtime)
    finally:
        # Default assembly.shutdown owns the same-inode socket cleanup.
        thread = app.state.services.requests.scheduler.thread
        assert thread is None or not thread.is_alive()
        assert socket_identity(runtime.path) is None
        runtime.observations['default_scheduler_joined_and_socket_removed'] = True
        runtime.check()


def submission(output='both'):
    supplied = json.loads((PRODUCT / 'tests/fixtures/onboarding/proposals/Q01.json').read_text())
    assert supplied['proposal'] == ORACLE['proposal']
    return StructuredSubmission(**envelope('request_submission', 'client_default_q01', 'w_demo'),
        mode='structured', payload=StructuredPayload(proposal=RequestProposal.model_validate(supplied['proposal'])),
        locale='zh-CN', output_mode=output)


def submit(client, *, output='both', key=None):
    reply = client.post(BASE + '/requests', json=submission(output).model_dump(mode='json'),
                        headers={'Idempotency-Key': key or 'default-' + uuid4().hex})
    assert reply.status_code == 202, 'default request submission refused: ' + str(reply.status_code)
    return JobSnapshot.model_validate(reply.json())


def wait_job(client, job_id):
    def ready():
        reply = client.get(BASE + '/jobs/' + job_id)
        assert reply.status_code == 200
        job = JobSnapshot.model_validate(reply.json())
        return job if job.state in {'completed', 'failed', 'cancelled', 'interrupted'} else None
    return wait_for(ready, 'default job terminal state')


def get_view(client, job):
    reply = client.get(BASE + '/dashboards/' + job.outputs.document_id)
    assert reply.status_code == 200
    view = DashboardReadView.model_validate(reply.json())
    assert view.version.object_id == job.outputs.version_id
    assert view.binding.binding_id == job.outputs.run_binding_id
    assert view.binding.job_id == job.object_id and view.refresh.state == 'ready'
    assert view.results[0].rows == ORACLE['expected_rows']
    assert [column.model_dump(mode='json') for column in view.results[0].columns] == ORACLE['expected_columns']
    assert view.results[0].completeness.model_dump(mode='json') == ORACLE['completeness']
    assert [cell.model_dump(mode='json') for cell in view.results[0].cell_quality] == ORACLE['cell_quality']
    assert [f.value for f in view.facts[0].facts] == [ORACLE['expected_rows'][0][0]]
    assert all(e.redacted and e.sql_template is None for e in view.evidence)
    for result in view.results:
        response = client.get(BASE + '/results/' + result.object_id)
        assert response.status_code == 200 and ResultEnvelope.model_validate(response.json()) == result
    for facts in view.facts:
        response = client.get(BASE + '/facts/' + facts.object_id)
        assert response.status_code == 200 and FactSet.model_validate(response.json()) == facts
    return view


def view_hashes(view):
    values = {'document': view.version.document_snapshot.model_dump(mode='json'),
              'version': view.version.model_dump(mode='json'), 'binding': view.binding.model_dump(mode='json'),
              'results': [r.model_dump(mode='json') for r in view.results],
              'facts': [r.model_dump(mode='json') for r in view.facts],
              'evidence': [r.model_dump(mode='json') for r in view.evidence]}
    return {key: bytes_hash(canonical_json(value)) for key, value in values.items()}


@contextmanager
def persisted(data_dir):
    # Read-only introspection never initializes another Database/offline writer.
    connection = sqlite3.connect((Path(data_dir) / 'state.sqlite3').as_uri() + '?mode=ro', uri=True)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def artifact(data_dir, kind, identifier):
    with persisted(data_dir) as connection:
        row = connection.execute('SELECT storage_ref,file_hash FROM artifacts WHERE workspace_id=? '
                                 'AND kind=? AND artifact_id=? AND available=1',
                                 ('w_demo', kind, identifier)).fetchone()
    assert row is not None
    path = Path(data_dir) / 'artifacts' / row['storage_ref']
    assert path.resolve() == path and path.parent == Path(data_dir) / 'artifacts'
    raw = path.read_bytes()
    assert bytes_hash(raw) == row['file_hash']
    value = json.loads(raw)
    return value.get('payload', value), row['file_hash']


def installation_snapshot(data_dir):
    kinds = ('resource_record', 'source_snapshot', 'catalog_draft', 'contract_record',
             'evidence_record', 'confirmation_record', 'catalog_release', 'content_artifact')
    with persisted(data_dir) as connection:
        workspace = dict(connection.execute('SELECT * FROM workspaces WHERE workspace_id=?', ('w_demo',)).fetchone())
        rows = connection.execute('SELECT kind,artifact_id,file_hash FROM artifacts WHERE workspace_id=? '
                                  'AND available=1 ORDER BY kind,artifact_id', ('w_demo',)).fetchall()
    hashes = {row['kind'] + ':' + row['artifact_id']: row['file_hash'] for row in rows if row['kind'] in kinds}
    release, _ = artifact(data_dir, 'catalog_release', workspace['active_catalog_id'])
    metadata, _ = artifact(data_dir, 'content_artifact', import_key('w_demo', 'energy-demo', '0.1.0'))
    receipt_raw = (Path(data_dir) / 'artifacts' / (metadata['content_hash'][7:] + '.json')).read_bytes()
    assert bytes_hash(receipt_raw) == metadata['content_hash']
    receipt = json.loads(receipt_raw)
    analysis, _ = artifact(data_dir, 'content_artifact', analysis_key(receipt['source_snapshot_id']))
    analysis_path = Path(data_dir) / 'artifacts' / (analysis['content_hash'][7:] + '.json')
    assert bytes_hash(analysis_path.read_bytes()) == analysis['content_hash']
    return {'active_catalog_id': workspace['active_catalog_id'], 'policy_version': workspace['policy_version'],
            'receipt': receipt, 'immutable_hashes': hashes, 'analysis_hash': analysis['content_hash'],
            'confirmed_contract_ids': release['contract_ids'],
            'source_snapshot_id': release['source_snapshot_id']}


def current_policy(data_dir):
    with persisted(data_dir) as connection:
        version = connection.execute('SELECT policy_version FROM workspaces WHERE workspace_id=?', ('w_demo',)).fetchone()[0]
        identifier = connection.execute('SELECT object_id FROM policy_releases WHERE workspace_id=? AND version=?',
                                        ('w_demo', version)).fetchone()[0]
    return artifact(data_dir, 'policy_release', identifier)[0]


def query_chain(data_dir, job, view):
    plan, _ = artifact(data_dir, 'governed_plan', job.outputs.plan_id)
    assert plan['request_id'] == job.request_id
    entries = [entry.model_dump(mode='json') for entry in view.binding.entries]
    assert len(entries) == 1 and entries[0]['plan_id'] == job.outputs.plan_id
    result, facts, evidence = view.results[0], view.facts[0], view.evidence[0]
    query, _ = artifact(data_dir, 'query_ir', result.query_id)
    assert query['plan_id'] == job.outputs.plan_id and plan['query_ids'] == [result.query_id]
    assert facts.result_id == result.object_id and evidence.query_id == result.query_id
    assert evidence.plan_id == job.outputs.plan_id
    assert entries[0]['result_id'] == result.object_id and entries[0]['fact_set_id'] == facts.object_id
    assert entries[0]['evidence_id'] == evidence.object_id and entries[0]['execution_id'] == result.execution_id
    with persisted(data_dir) as connection:
        event = json.loads(connection.execute('SELECT snapshot FROM job_events WHERE workspace_id=? '
            'AND job_id=? ORDER BY seq DESC LIMIT 1', ('w_demo', job.object_id)).fetchone()[0])
    assert event['state'] == 'completed' and event['stage'] == 'terminal'
    assert event['artifact_ref'] == job.outputs.version_id and event['seq'] == job.last_seq
    return {'plan_id': job.outputs.plan_id, 'plan_request_id': plan['request_id'],
            'binding_entries': entries, 'terminal_event': event}


def saved_artifact_hashes(data_dir, job, view):
    identities = [('governed_plan', job.outputs.plan_id), ('document_version', job.outputs.version_id),
                  ('run_binding', job.outputs.run_binding_id)]
    identities += [('result_envelope', result.object_id) for result in view.results]
    identities += [('fact_set', facts.object_id) for facts in view.facts]
    identities += [('query_evidence', evidence.object_id) for evidence in view.evidence]
    identities += [('query_ir', result.query_id) for result in view.results]
    identities += [('execution_record', result.execution_id) for result in view.results]
    return {kind + ':' + identifier: artifact(data_dir, kind, identifier)[1] for kind, identifier in identities}


def output_counts(database):
    with database.transaction(write=False) as connection:
        counts = {kind: connection.execute(select(func.count()).select_from(m.artifacts).where(
            m.artifacts.c.workspace_id == 'w_demo', m.artifacts.c.kind == kind)).scalar() for kind in OUTPUT_KINDS}
        for name, table in [('dashboards', m.dashboards), ('versions', m.document_versions), ('recipes', m.query_recipes)]:
            counts[name] = connection.execute(select(func.count()).select_from(table)).scalar()
        return counts


def output_hashes(database):
    with database.transaction(write=False) as connection:
        rows = connection.execute(select(m.artifacts).where(m.artifacts.c.kind.in_(OUTPUT_KINDS))).mappings()
        hashes = {row['kind'] + ':' + row['artifact_id']: bytes_hash(database.store.read(
            row['storage_ref'], row['file_hash'])) for row in rows}
        # SQLAlchemy column keys can be quoted_name (a str subclass); contract
        # canonical JSON deliberately requires exact built-in string keys.
        heads = [{str(key): value for key, value in row.items()}
                 for row in connection.execute(select(m.dashboards)).mappings()]
        return {'artifacts': hashes, 'dashboard_heads_hash': bytes_hash(canonical_json(heads))}


def execution_records(database, job_id):
    with database.transaction(write=False) as connection:
        artifacts = Artifacts(database, connection)
        identifiers = connection.execute(select(m.artifacts.c.artifact_id).where(
            m.artifacts.c.workspace_id == 'w_demo', m.artifacts.c.kind == 'execution_record')).scalars()
        records = [artifacts.get('w_demo', 'execution_record', identifier, ExecutionRecord) for identifier in identifiers]
    return [row for row in records if row.job_id == job_id]


def empty_terminal(database, job):
    assert job.outputs.model_dump(mode='json') == {
        'plan_id': None, 'result_ids': [], 'fact_set_id': None,
        'document_id': None, 'version_id': None, 'run_binding_id': None}
    with database.transaction(write=False) as connection:
        event = Jobs(database, connection).events('w_demo', job.object_id)[-1]
    assert event.stage == 'terminal' and event.state == job.state and event.seq == job.last_seq
    assert event.artifact_ref is None
    return event.model_dump(mode='json')


@contextmanager
def observe_execution(monkeypatch, database, callback=None):
    captured = []
    original = QueryExecutor.execute
    def execute(executor, *args):
        if executor.compiler.planner.repository.db is not database:
            return original(executor, *args)
        assert type(executor) is QueryExecutor
        assert type(executor.compiler) is Compiler and type(executor.compiler.planner) is Planner
        captured.append({'executor': executor, 'request_id': executor.compiler.planner.request_id})
        answer = original(executor, *args)
        captured[-1]['answer'] = answer
        if callback is not None:
            callback(executor, answer)
        return answer
    with monkeypatch.context() as patch:
        # Observe the actual constructed QueryExecutor; factory/planner/compiler/
        # executor/facts/presenter retain the default production composition.
        patch.setattr(QueryExecutor, 'execute', execute)
        yield captured


def drain(service):
    wait_for(lambda: service.scheduler.queue.unfinished_tasks == 0, 'default scheduler child cleanup')


def ipc_exchange(local, operation, request, *, wrong_nonce=False):
    message = {'operation': operation, 'input': request.model_dump(mode='json'),
               'instance_nonce': 'incorrect' if wrong_nonce else local.installation.identity.instance_nonce,
               'session_id': local.installation.admin_ref, 'workspace_id': 'w_demo'}
    result = subprocess.run([sys.executable, '-m', 'openbi.runtime.ipc_client'],
        cwd=local.runtime.path, input=canonical_json(message).decode() + '\n',
        text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, 'owned IPC client did not complete'
    return validate_reply(operation, json.loads(result.stdout))


def validate_openapi(app):
    from application.openapi_audit import audit
    checked = audit(app.openapi())
    assert checked['schema_errors'] == [] and checked['metadata_matches'], checked
    assert len(checked['routes']) == 24
    return checked


def record_safe(record_property, observations):
    # Values are selected explicitly above. Reject accidental credential inclusion
    # before Recorder stores report.user_properties in external raw evidence.
    value = json.loads(json.dumps(observations))
    def inspect(item):
        if isinstance(item, dict):
            assert not {'bootstrap_token', 'cookie_token', 'csrf_token', 'instance_nonce', 'nonce'} & set(item)
            for nested in item.values(): inspect(nested)
        elif isinstance(item, list):
            for nested in item: inspect(nested)
    inspect(value)
    record_property('default_observations', value)
