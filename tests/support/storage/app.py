"""Native storage integrated fixture over the uninjected production installation."""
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
from runtime.server import server
from storage.runtime_budget import client_argv, IPC_PROCESS_TIMEOUT_SECONDS, STARTUP_TIMEOUT_SECONDS
from openbi.api.app import create_app
from openbi.application.query_services import RealQueryServices
from openbi.config.settings import load_settings
from openbi.domain.contracts import DashboardReadView, JobSnapshot, StructuredSubmission
from openbi.domain.hashing import bytes_hash, canonical_json
from openbi.policy.identity import PermissionGate
from openbi.policy.session import FileSecretStore, SessionCredentials
from openbi.runtime.admin_cli import validate_reply
from openbi.runtime.errors import RuntimeFailure
from openbi.runtime.isolated import footprint, lease
from openbi.runtime.lifecycle import default_argv, socket_identity, write_private
from openbi.runtime.preflight import permission_evidence
from openbi.runtime.processes import identity
from openbi.storage.repositories import envelope

PRODUCT = Path(__file__).resolve().parents[3]
BASE = '/api/v1/workspaces/w_demo'
BUDGET = 20_000_000
ORACLE = json.loads((PRODUCT / 'tests/fixtures/onboarding/oracle.json').read_text())['questions']['Q01']


def wait(predicate, description, timeout=60):
    end = monotonic() + timeout
    while monotonic() < end:
        value = predicate()
        if value:
            return value
        sleep(.03)
    raise AssertionError('timed out waiting for ' + description)


@dataclass
class Runtime:
    owned: object
    settings: object
    observations: dict

    @property
    def path(self):
        return self.owned.path

    @property
    def url(self):
        return 'http://127.0.0.1:' + str(self.settings.port)

    def check(self):
        proof = self.owned.check()
        used = footprint(self.path)
        assert used <= BUDGET
        self.observations['peak_observed_bytes'] = max(used, self.observations.get('peak_observed_bytes', 0))
        return proof


@contextmanager
def runtime_data(name):
    external = Path(os.environ['OPENBI_EVIDENCE_DIR']) / 'integrated-R1/capabilities'
    external.mkdir(parents=True, exist_ok=True)
    with lease() as owned:
        proof = owned.check()
        assert proof['maximum_bytes'] - proof['used_bytes'] >= BUDGET
        capability = owned.capability()
        write_private(external / (name + '-' + owned.path.name + '.json'), capability)
        # Probe a new loopback port; the public lifecycle refuses a later collision.
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        settings = load_settings(data_dir=str(owned.path), allowed_resource_roots=[str(owned.path)],
                                 environ={}, cli={'port': port, 'mode': 'offline',
                                 'query': {'timeout_ms': 30000, 'threads': 1, 'temp_mib': 16}})
        assert settings.host == '127.0.0.1' and settings.data_dir == str(owned.path)
        value = Runtime(owned, settings, {'native_permission_evidence': proof['permission_evidence'],
            'capability_hash': bytes_hash(canonical_json(capability)), 'declared_budget_bytes': BUDGET,
            'default_dependencies': True, 'actual_secret_store': True, 'external_model_calls': 0,
            'configured_query_timeout_ms': settings.query.timeout_ms})
        value.check()
        old = os.environ.get('PYTHONPATH')
        os.environ['PYTHONPATH'] = str(PRODUCT / 'src')
        try:
            yield value
        finally:
            if old is None:
                os.environ.pop('PYTHONPATH', None)
            else:
                os.environ['PYTHONPATH'] = old
            log = owned.path / 'server.log'
            if log.is_file():
                target = external.parent / (name + '-' + owned.path.name + '-server.log')
                target.write_bytes(log.read_bytes())
                target.chmod(0o600)
            value.check()
        path = owned.path
    assert not path.exists()
    value.observations['own_lease_cleaned'] = True


def credentials(path):
    directory = path / 'secrets'
    PermissionGate().require(directory)
    reference = json.loads((directory / 'installation.json').read_text())['admin_session_ref']
    file = directory / (reference + '.json')
    assert file.stat().st_uid == os.geteuid() and file.stat().st_mode & 0o077 == 0
    assert PermissionGate.acl_state(file)['status'] == 'empty'
    return SessionCredentials(**json.loads(file.read_text()))


def authenticate(client, secret, url):
    client.cookies.clear()
    client.cookies.set('openbi_session', secret.cookie_token)
    client.headers.update({'Origin': url, 'X-CSRF-Token': secret.csrf_token})


@contextmanager
def normal_app(runtime):
    try:
        with server(runtime.settings, argv_factory=default_argv,
                    permission_gate=permission_evidence, timeout=STARTUP_TIMEOUT_SECONDS) as receipt:
            assert identity(receipt.pid)
            with httpx.Client(base_url=receipt.url, trust_env=False, timeout=15) as client:
                authenticate(client, credentials(runtime.path), runtime.url)
                assert client.get('/health/ready').status_code == 200
                yield receipt, client
    except RuntimeFailure as error:
        diagnostic = getattr(error, 'isolation_diagnostic', None)
        value = {'code': error.code, 'isolation_diagnostic': diagnostic}
        folder = Path(os.environ['OPENBI_EVIDENCE_DIR']) / 'integrated-R1'
        write_private(folder / ('native-start-failure-' + runtime.path.name + '.json'), value)
        raise
    wait(lambda: not identity(receipt.pid), 'owned runtime exit', timeout=10)
    assert socket_identity(runtime.path) is None
    runtime.check()


@contextmanager
def local_app(runtime):
    app = create_app(settings=runtime.settings, instance_nonce=uuid4().hex)
    installation = app.state.installation
    assert type(installation.secrets) is FileSecretStore
    assert type(app.state.services.requests.queries) is RealQueryServices
    try:
        with TestClient(app, base_url=runtime.url) as client:
            authenticate(client, installation.secrets.get(installation.admin_ref), runtime.url)
            assert client.get('/health/ready').status_code == 200
            yield app, client, installation
    finally:
        thread = app.state.services.requests.scheduler.thread
        assert thread is None or not thread.is_alive()
        assert socket_identity(runtime.path) is None
        runtime.check()


def ipc(installation, operation, payload, *, session=None, wrong_nonce=False):
    # A local app lifespan has no runtime lifecycle instance file. Use the same
    # actual native client against its real socket, with current installation nonce.
    message = {'operation': operation, 'input': payload.model_dump(mode='json'),
        'instance_nonce': 'incorrect' if wrong_nonce else installation.identity.instance_nonce,
        'session_id': session or installation.admin_ref, 'workspace_id': 'w_demo'}
    result = subprocess.run(client_argv(sys.executable),
        cwd=installation.directory, input=canonical_json(message).decode() + '\n',
        capture_output=True, text=True, timeout=IPC_PROCESS_TIMEOUT_SECONDS)
    assert result.returncode == 0, 'native IPC client did not complete'
    return validate_reply(operation, json.loads(result.stdout))


def submission(output='both'):
    supplied = json.loads((PRODUCT / 'tests/fixtures/onboarding/proposals/Q01.json').read_text())
    assert supplied['proposal'] == ORACLE['proposal']
    return StructuredSubmission.model_validate({**envelope('request_submission', 'storage_integrated_q01', 'w_demo'),
        'mode': 'structured', 'payload': {'proposal': supplied['proposal']}, 'locale': 'zh-CN', 'output_mode': output})


def submit(client, key, output='both'):
    reply = client.post(BASE + '/requests', json=submission(output).model_dump(mode='json'),
                        headers={'Idempotency-Key': key})
    assert reply.status_code == 202, reply.json()
    return JobSnapshot.model_validate(reply.json())


def terminal(client, identifier):
    def poll():
        reply = client.get(BASE + '/jobs/' + identifier)
        assert reply.status_code == 200
        job = JobSnapshot.model_validate(reply.json())
        return job if job.state in {'completed', 'failed', 'interrupted', 'cancelled'} else None
    return wait(poll, 'real query terminal')


def view(client, job, historical=False):
    assert job.state == 'completed' and job.outputs.document_id is not None, job.model_dump(mode='json')
    path = BASE + '/dashboards/' + job.outputs.document_id
    if historical:
        path += '/versions/' + job.outputs.version_id
    response = client.get(path)
    assert response.status_code == 200
    answer = DashboardReadView.model_validate(response.json())
    assert answer.version.object_id == job.outputs.version_id
    assert answer.results[0].rows == ORACLE['expected_rows']
    assert [f.value for f in answer.facts[0].facts] == [ORACLE['expected_rows'][0][0]]
    assert all(e.redacted and e.sql_template is None for e in answer.evidence)
    return answer


@contextmanager
def persisted(path):
    connection = sqlite3.connect((path / 'state.sqlite3').as_uri() + '?mode=ro', uri=True)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def hashes(path):
    with persisted(path) as c:
        # Authorization creates fresh context records on reads; they are not
        # saved document/query/import content and do not change their hashes.
        rows = c.execute('SELECT kind,artifact_id,storage_ref,file_hash FROM artifacts WHERE available=1 AND kind<>?',
                         ('access_context',)).fetchall()
    for row in rows:
        assert bytes_hash((path / 'artifacts' / row['storage_ref']).read_bytes()) == row['file_hash']
    return {r['kind'] + ':' + r['artifact_id']: r['file_hash'] for r in rows}


def active(path):
    with persisted(path) as c:
        return c.execute('SELECT active_catalog_id FROM workspaces WHERE workspace_id=?', ('w_demo',)).fetchone()[0]


def record(record_property, runtime, **values):
    # Native proofs omit private paths; only capabilities/raw logs in tmp contain them.
    record_property('real_storage_app', {**runtime.observations, **values})
