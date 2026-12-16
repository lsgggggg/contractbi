"""Real default-app consumers; only inputs and delegated driver observations.

No application dependency, permission proof, credential store, persisted graph,
query result or oracle is injected. application/runtime public fixtures own native assembly,
leases and cleanup. Trusted manifest/configuration registration uses real IPC.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import socket
import subprocess
import sys
from threading import Lock
from time import monotonic
from uuid import uuid4

from application.default_app import (
    BASE, PRODUCT, artifact, authenticate, installation_snapshot,
    local_app, wait_for,
)
from onboarding.variations import construct, create_v8_database
from openbi.domain.contracts import (
    CatalogApproval, CatalogInspectInput, CatalogPublishInput, DashboardReadView,
    ImportInput, JobSnapshot, RequestProposal, ResourceRegisterInput,
    SessionCreateInput, StructuredPayload, StructuredSubmission,
)
from openbi.domain.hashing import bytes_hash, content_hash
from openbi.domain.semantics import validate_domain
from openbi.storage.repositories import envelope
from openbi.config.settings import RuntimeSettings
from openbi.runtime.isolated import footprint, lease
from openbi.runtime.lifecycle import write_private
from openbi.runtime.admin_cli import validate_input, validate_reply
from tests.support.execution.driver_spy import DriverSpy, read_log
from tests.support.execution.diagnostics import CaseObservations, management_journal, request_identifiers
from tests.support.execution.timing import POSITIVE_QUERY_TIMEOUT_MS, QUERY_STARTUP_BUDGET_MS

ORACLE_PATH = PRODUCT / 'tests/fixtures/onboarding/oracle.json'
ORACLE = json.loads(ORACLE_PATH.read_text())
MODULE_BUDGET = 80_000_000


def wait_job(client, job_id, *, timeout_ms=POSITIVE_QUERY_TIMEOUT_MS):
    """Observe actual HTTP terminal state within query budget plus commit/reap."""
    def ready():
        reply = client.get(BASE + '/jobs/' + job_id)
        assert reply.status_code == 200
        job = JobSnapshot.model_validate(reply.json())
        return job if job.state in {'completed', 'failed', 'cancelled', 'interrupted'} else None
    return wait_for(ready, 'execution actual job terminal state',
                    timeout=(QUERY_STARTUP_BUDGET_MS + timeout_ms) / 1000 + 10)


@dataclass
class IntegratedRuntime:
    lease: object
    settings: RuntimeSettings
    observations: dict

    @property
    def path(self): return self.lease.path

    @property
    def url(self): return 'http://127.0.0.1:' + str(self.settings.port)

    def check(self):
        proof = self.lease.check()  # Native shared-root 200 MB limit and permission evidence.
        used = footprint(self.path)
        assert used <= MODULE_BUDGET, 'declared execution module runtime budget exceeded'
        self.observations['runtime_peak_observed_bytes'] = max(
            used, self.observations['runtime_peak_observed_bytes'])
        return proof


@contextmanager
def integrated_runtime(case_id, external, timeout_ms):
    external = Path(external).resolve()
    with lease() as owned:
        proof = owned.check()
        assert proof['maximum_bytes'] - proof['used_bytes'] >= MODULE_BUDGET
        assert not external.is_relative_to(owned.root)
        capability = owned.capability()
        write_private(external / (case_id.replace('.', '-') + '-lease-capability.json'), capability)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0)); port = probe.getsockname()[1]
        mapping = RuntimeSettings.defaults(str(owned.path), [str(owned.path)]).to_mapping()
        mapping['port'] = port
        mapping['query'].update(timeout_ms=timeout_ms, threads=1, temp_mib=16)
        runtime = IntegratedRuntime(owned, RuntimeSettings.from_mapping(mapping), {
            'default_assembly': True, 'injected_application_dependencies': False,
            'native_permission_evidence': proof['permission_evidence'],
            'lease_capability_hash': bytes_hash(json.dumps(capability, sort_keys=True).encode()),
            'declared_runtime_budget_bytes': MODULE_BUDGET, 'query_temp_mib': 16,
            'runtime_peak_observed_bytes': 0})
        runtime.check()
        inherited = os.environ.get('PYTHONPATH'); os.environ['PYTHONPATH'] = str(PRODUCT / 'src')
        try:
            yield runtime
        finally:
            if inherited is None: os.environ.pop('PYTHONPATH', None)
            else: os.environ['PYTHONPATH'] = inherited
            runtime.check()
        path = owned.path
    assert not path.exists()
    runtime.observations['lease_cleaned'] = True


class NativeIPC:
    """Reuse library loading, while opening and checking a real socket each call."""
    def __init__(self, path, external):
        code = ('import sys,json; from openbi.domain.hashing import parse_json; '
                'from openbi.runtime.ipc_client import exchange\n'
                'for line in sys.stdin.buffer:\n'
                ' assert len(line)<=65536\n'
                ' print(json.dumps(exchange(parse_json(line),timeout=65)),flush=True)\n')
        self.stderr = (Path(external) / 'protected-ipc.stderr.log').open('wb')
        self.process = subprocess.Popen([sys.executable, '-u', '-c', code], cwd=path,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr)
        os.set_blocking(self.process.stdout.fileno(), False)
        self.lock, self.calls = Lock(), 0

    def exchange(self, message):
        from openbi.domain.hashing import canonical_json, parse_json
        with self.lock:
            assert self.process.poll() is None, 'native runtime IPC client stopped'
            self.process.stdin.write(canonical_json(message) + b'\n')
            self.process.stdin.flush()
            deadline, data = monotonic() + 75, bytearray()
            while b'\n' not in data:
                remaining = deadline - monotonic()
                assert remaining > 0, 'native runtime IPC reply deadline'
                ready, _, _ = select.select([self.process.stdout], [], [], remaining)
                assert ready, 'native runtime IPC reply deadline'
                block = os.read(self.process.stdout.fileno(), 4096)
                assert block, 'native runtime IPC client did not complete'
                data.extend(block)
                assert len(data) <= 1024 * 1024
            self.calls += 1
            return parse_json(bytes(data).split(b'\n', 1)[0])

    def close(self):
        self.process.stdin.close()
        try: self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=5)
        self.process.stdout.close()
        self.stderr.close()
        assert self.process.poll() is not None


def ipc_exchange(local, operation, request, *, workspace='w_demo'):
    """Consume runtime's actual protected exchange with an explicit import deadline.

    application's per-case helper selects a shorter management budget. A real fresh
    import has onboarding's 60 s preparation budget, so this consumer uses the public
    exchange(timeout=65) and a 75 s bounded transport child. No handler, peer UID
    check, nonce, DTO or reply is substituted; credentials remain only in stdin.
    """
    with management_journal(local).observe(operation, request_identifiers(request, workspace)) as record:
        typed = validate_input(operation, request.model_dump(mode='json'))
        message = {'operation': operation, 'input': typed.model_dump(mode='json'),
            'instance_nonce': local.installation.identity.instance_nonce,
            'session_id': local.installation.admin_ref, 'workspace_id': workspace}
        record['stage'] = 'protected_ipc_exchange'
        reply = local._execution_ipc.exchange(message)
        record['reply'] = reply
        record['ok'] = reply.get('ok') if isinstance(reply, dict) else None
        record['stage'] = 'reply_validation'
        validated = validate_reply(operation, reply)
        record['ok'] = validated['ok']
        record['stage'] = 'reply_received'
        return validated


@contextmanager
def actual_app(case_id, external, *, timeout_ms=POSITIVE_QUERY_TIMEOUT_MS):
    with integrated_runtime(case_id, external, timeout_ms) as runtime:
        with local_app(runtime) as local:
            assert runtime.settings.model.providers == []
            local._execution_ipc = NativeIPC(runtime.path, external)
            try:
                yield local
            finally:
                local._execution_ipc.close()
                runtime.observations.update(protected_ipc_process_pid=local._execution_ipc.process.pid,
                    protected_ipc_actual_exchanges=local._execution_ipc.calls, protected_ipc_joined=True)


@contextmanager
def driver_window(local, external, case_id, *, barrier=None, release=None):
    management_journal(local)
    factory = local.service.queries
    original = factory.driver_factory
    log = Path(external) / (case_id + '-driver.jsonl')
    spy = DriverSpy(str(log), uuid4().hex, case_id=case_id,
                    barrier=str(barrier) if barrier else None,
                    release=str(release) if release else None)
    spy.lifecycle = str(log.with_suffix('.lifecycle.jsonl'))
    local._execution_last_window = None
    factory.driver_factory = spy
    try:
        yield spy
    finally:
        factory.driver_factory = original
        local._execution_last_window = observations(local, spy)


def send(local, proposal, *, key=None, output='both'):
    raw = proposal.model_dump(mode='json') if isinstance(proposal, RequestProposal) else dict(proposal)
    raw['workspace_id'] = 'w_demo'
    request = StructuredSubmission(**envelope('request_submission', 'submit_' + uuid4().hex, 'w_demo'),
        mode='structured', payload=StructuredPayload(proposal=RequestProposal.model_validate(raw)),
        locale='zh-CN', output_mode=output)
    response = local.client.post(BASE + '/requests', json=request.model_dump(mode='json'),
        headers={'Idempotency-Key': key or 'execution-' + uuid4().hex})
    assert response.status_code == 202, response.json().get('error')
    return JobSnapshot.model_validate(response.json())


def read_view(local, job):
    response = local.client.get(BASE + '/dashboards/' + job.outputs.document_id)
    assert response.status_code == 200
    return DashboardReadView.model_validate(response.json())


def check_answer(local, job, expected):
    assert job.state == 'completed' and job.outcome == 'answered', job.error
    view = read_view(local, job)
    assert len(view.results) == len(view.facts) == len(view.evidence) == 1
    result, facts, evidence = view.results[0], view.facts[0], view.evidence[0]
    assert result.rows == expected['expected_rows']
    assert [c.model_dump(mode='json') for c in result.columns] == expected['expected_columns']
    if 'completeness' in expected:
        assert result.completeness.model_dump(mode='json') == expected['completeness']
    else:
        for field in ('status', 'expected_entities', 'observed_entities', 'missing_cells'):
            if field in expected:
                assert getattr(result.completeness, field) == expected[field]
    quality = expected.get('cell_quality')
    if isinstance(quality, list):
        assert [c.model_dump(mode='json') for c in result.cell_quality] == quality
    elif isinstance(quality, str):
        assert all(c.status == quality for c in result.cell_quality)
    assert result.row_count == len(result.rows)
    validate_domain('FactSet', facts.model_dump(mode='json'), {'ResultEnvelope': result.model_dump(mode='json')})
    assert facts.completeness == result.completeness
    if result.completeness.status in {'incomplete', 'coverage_unknown', 'truncated'}:
        assert not any(f.kind == 'scalar' for f in facts.facts)
    assert evidence.redacted and evidence.sql_template is None
    for suffix, value in (('results', result), ('facts', facts), ('query-evidence', evidence)):
        response = local.client.get(BASE + '/' + suffix + '/' + value.object_id)
        assert response.status_code == 200 and response.json() == value.model_dump(mode='json')
        assert response.headers['cache-control'] == 'no-store'
    return view


@contextmanager
def reader_identity(local):
    saved_cookies, saved_headers = dict(local.client.cookies), dict(local.client.headers)
    receipt = ipc_exchange(local, 'session.create', SessionCreateInput(
        workspace_id='w_demo', identity_mode='synthetic', actor_id='reader_a'))
    assert receipt['ok']
    credentials = local.installation.secrets.get(receipt['data']['session_file_ref'])
    local.client.cookies.clear()
    authenticate(local.client, credentials, local.runtime.url)
    try:
        yield receipt['data']
    finally:
        local.client.cookies.clear(); local.client.cookies.update(saved_cookies)
        local.client.headers.clear(); local.client.headers.update(saved_headers)


def publish_import(local, receipt, *, expect_error=None):
    inspected = ipc_exchange(local, 'catalog.inspect', CatalogInspectInput(draft_id=receipt['catalog_draft_id']))
    assert inspected['ok']
    draft = inspected['data']['draft']
    approval = CatalogApproval(draft_id=draft['draft_id'], draft_hash=draft['content_hash'],
        contract_ids=draft['contract_ids'], evidence_ids=sorted({e['evidence_id']
            for contract in inspected['data']['contracts'] for e in contract['evidence']}),
        decision='confirm', note='execution integrated explicit administrator review of registered definitions')
    confirmed = ipc_exchange(local, 'catalog.confirm', approval)
    if not confirmed['ok']:
        assert expect_error and confirmed['error']['code'] == expect_error
        return confirmed
    base = installation_snapshot(local.runtime.path)['active_catalog_id']
    published = ipc_exchange(local, 'catalog.publish', CatalogPublishInput(draft_id=draft['draft_id'],
        confirmation_id=confirmed['data']['confirmation_id'], base_catalog_release_id=base))
    if expect_error:
        assert not published['ok'] and published['error']['code'] == expect_error
    else:
        assert published['ok'] and published['data']['active']
    return published


def import_pack(local, external, variation):
    # Input generation is onboarding-owned and independent of the compiler and oracle.
    prepared = Path(external) / ('input-' + variation.lower())
    construct(variation, prepared)
    target = local.runtime.path / 'inputs' / ('execution-' + variation.lower() + '-' + uuid4().hex[:8])
    shutil.copytree(prepared, target, ignore=shutil.ignore_patterns('variation.json'))
    if variation == 'V4':
        # The R2 fixture changes the manifest only. The same declared V4
        # domain removal must be explicit in the separately registered catalog
        # configuration, which onboarding correctly compares against that manifest.
        manifest = json.loads((target / 'pack.yaml').read_text())
        configuration_path = target / 'semantic/catalog.json'
        configuration = json.loads(configuration_path.read_text())
        configuration['dimensions'] = manifest['dimensions']
        configuration['content_hash'] = content_hash('catalog_release', configuration)
        configuration_path.write_text(json.dumps(configuration, ensure_ascii=False) + '\n')
    data, kind = target / 'data-spec/station_day.csv', 'csv'
    if variation == 'V8':
        # A real DuckDB file carries the unapproved physical column; the normal
        # CSV manifest retains its explicit approved scope. Real onboarding scans it.
        hidden = target / 'physical'
        create_v8_database(hidden)
        data, kind = hidden / 'data.duckdb', 'duckdb'
        base = PRODUCT / 'samples/energy-demo'
        for filename in ('station_day.csv', 'stations.csv'):
            shutil.copyfile(base / 'data-spec' / filename, target / 'data-spec' / filename)
        manifest = json.loads((target / 'pack.yaml').read_text())
        for declaration in manifest['files']:
            declaration['sha256'] = hashlib.sha256((target / declaration['relative_path']).read_bytes()).hexdigest()
        (target / 'pack.yaml').write_text(json.dumps(manifest, ensure_ascii=False) + '\n')
    tag = variation.lower() + uuid4().hex[:8]
    refs = {name: 'res_' + name + '_' + tag for name in ('data', 'manifest', 'configuration')}
    for name, path, resource_kind in (
        ('data', data, kind), ('manifest', target / 'pack.yaml', 'manifest'),
        ('configuration', target / 'semantic/catalog.json', 'manifest')):
        response = ipc_exchange(local, 'resource.register', ResourceRegisterInput(
            resource_id=refs[name], workspace_id='w_demo', kind=resource_kind,
            absolute_path=str(path), expected_file_hash=bytes_hash(path.read_bytes())))
        assert response['ok'] and 'canonical_path' not in response['data']
    # This is trusted installation input registration, not app injection or an
    # ordinary HTTP-selected configuration path. All services stay production.
    local.installation.administration.configurations[('w_demo', refs['manifest'])] = refs['configuration']
    response = ipc_exchange(local, 'data.import', ImportInput(
        resource_ref=refs['data'], manifest_ref=refs['manifest']))
    local.runtime.check()
    return response


def restore_baseline(local):
    reply = ipc_exchange(local, 'data.import', ImportInput(resource_ref='res_data', manifest_ref='res_manifest'))
    assert reply['ok'] and reply['data']['reused']
    published = publish_import(local, reply['data'])
    local._execution_verified_baseline = published['data']['catalog_release_id']
    assert installation_snapshot(local.runtime.path)['active_catalog_id'] == local._execution_verified_baseline
    return published


@contextmanager
def case_state(local, *, timeout_ms=POSITIVE_QUERY_TIMEOUT_MS, explicit_publication=False):
    """Reuse one real lifespan; restore mutable inputs through real services."""
    from openbi.config.settings import RuntimeSettings
    from openbi.domain.contracts import PolicyPublishInput, PolicyRelease
    # Reuse only our own actual, previously confirmed publication. Every case
    # reads the real persisted active pointer; a variation/new source forces
    # real import, inspect, approval and publication again.
    if not explicit_publication and installation_snapshot(local.runtime.path)['active_catalog_id'] != getattr(
            local, '_execution_verified_baseline', None):
        restore_baseline(local)
    cookies, headers = dict(local.client.cookies), dict(local.client.headers)
    factory = local.service.queries
    settings = factory.settings
    with local.installation.db.transaction(write=False) as connection:
        policy = local.installation.auth.policy(connection, 'w_demo')
    mapping = settings.to_mapping(); mapping['query']['timeout_ms'] = timeout_ms
    factory.settings = RuntimeSettings.from_mapping(mapping)
    try:
        yield local
    finally:
        factory.settings = settings
        local.client.cookies.clear(); local.client.cookies.update(cookies)
        local.client.headers.clear(); local.client.headers.update(headers)
        with local.installation.db.transaction(write=False) as connection:
            current = local.installation.auth.policy(connection, 'w_demo')
        if current.grants != policy.grants or current.denies != policy.denies:
            raw = policy.model_dump(mode='json')
            raw.update(object_id='policy_restore_' + uuid4().hex, version=current.version + 1)
            raw['content_hash'] = content_hash('policy_release', raw)
            reply = ipc_exchange(local, 'policy.publish', PolicyPublishInput(
                base_policy_version=current.version, policy=PolicyRelease.model_validate(raw)))
            assert reply['ok']
        local.runtime.check()


def revoke(local, *, reads_only=False):
    with local.installation.db.transaction(write=False) as connection:
        old = local.installation.auth.policy(connection, 'w_demo')
    raw = old.model_dump(mode='json')
    raw.update(object_id='policy_execution_' + uuid4().hex, version=old.version + 1)
    for grant in raw['grants']:
        if grant['actor_id'] == 'owner1' and grant['actions'] != ['admin']:
            grant['actions'] = ['edit'] if reads_only else []
    raw['grants'] = [g for g in raw['grants'] if g['actions']]
    raw['content_hash'] = content_hash('policy_release', raw)
    from openbi.domain.contracts import PolicyPublishInput, PolicyRelease
    reply = ipc_exchange(local, 'policy.publish', PolicyPublishInput(
        base_policy_version=old.version, policy=PolicyRelease.model_validate(raw)))
    assert reply['ok']
    return reply['data']


def observations(local, spy=None):
    management_journal(local)
    rows = read_log(spy.log) if spy else []
    return CaseObservations({**local.runtime.observations, 'transport': 'default application app, real storage sessions/storage, protected IPC',
        'driver_events': rows, 'driver_analysis_calls': sum(r['kind'] == 'analysis' for r in rows),
        'driver_control_calls': sum(r['kind'] == 'control' for r in rows),
        'spawn_lifecycle': read_log(spy.lifecycle) if spy and spy.lifecycle else [],
        'oracle_sha256': hashlib.sha256(ORACLE_PATH.read_bytes()).hexdigest()})
