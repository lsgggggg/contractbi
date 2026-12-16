"""onboarding real files + confirmed graph, storage real SQLite policy and sessions."""
from dataclasses import dataclass, replace
from pathlib import Path
import json
import shutil
from sqlalchemy import update
from openbi.domain.contracts import *
from openbi.domain.hashing import content_hash, bytes_hash
from openbi.storage import Database, Artifacts
from openbi.storage.repositories import auxiliary, now
from openbi.storage import models as state_models
from openbi.workspace import WorkspaceService
from openbi.policy import Authorizer, PolicyService
from openbi.policy.session import SessionService
from openbi.config.settings import RuntimeSettings
from openbi.connections.resources import ResourceFiles
from openbi.planning.validate import QueryRepository
from openbi.planning.planner import Planner
from openbi.compiler.duckdb import Compiler
from openbi.execution.runner import QueryExecutor
from .driver_spy import DriverSpy, analysis_calls
from .faults import Cancellation
from .timing import POSITIVE_QUERY_TIMEOUT_MS

PRODUCT = Path(__file__).resolve().parents[3]


class Secrets:
    def __init__(self): self.values = {}
    def put(self, ref, credentials): self.values[ref] = credentials
    def get(self, ref): return self.values[ref]


@dataclass
class Resources:
    record: ResourceRecord
    def resolve(self, snapshot, connection):
        assert snapshot.connection_id == connection.object_id
        return self.record


class Fixture:
    def __init__(self, root, name='energy-demo', variation=None, query_settings=None, case_id='probe'):
        root = Path(root).resolve(); root.mkdir(parents=True, exist_ok=True)
        self.root = root
        graph = json.loads((PRODUCT / 'tests/fixtures/onboarding/graphs' / (name + '.json')).read_text())
        self.path = root / 'data.duckdb'
        from openbi.connections.duckdb_source import controlled_database
        from openbi.connections.snapshot import snapshot
        from tests.support.onboarding.fixtures import LIMITS, CLOCK, source_inputs
        from tests.support.onboarding.variations import create_v8_database
        _, tables = source_inputs(name)
        if variation == 'V8':
            generated = root / 'hidden-column'
            create_v8_database(generated)
            shutil.copy2(generated / 'data.duckdb', self.path)
        elif variation in {'V1', 'NULL', 'PAD', 'LARGE'}:
            conn = ConnectionSpec.model_validate(graph['connection'])
            changed = []
            for item in tables:
                if item.table.table_id == 't_energy':
                    rows = [dict(r) for r in item.rows]
                    if variation in {'V1', 'PAD'}:
                        rows = [r for r in rows if (r['f_site'], r['f_day']) != ('C', '2026-09-30')]
                    elif variation == 'LARGE':
                        for row in rows:
                            if row['f_site'] == 'C': row['f_site'] = 'C' + 'x' * 250
                    else:
                        for row in rows:
                            if (row['f_site'], row['f_day']) == ('C', '2026-09-30'): row['f_meter'] = None
                        table = item.table.model_copy(update={'columns': [c.model_copy(update={'nullable': True})
                            if c.column_id == 'f_meter' else c for c in item.table.columns]})
                        item = replace(item, table=table)
                    item = replace(item, rows=tuple(rows), table=item.table.model_copy(update={'row_count': len(rows)}))
                changed.append(item)
            controlled_database('write', self.path, tuple(changed), LIMITS)
            graph['snapshot'] = snapshot(conn, tuple(changed), 'snap_fixture', CLOCK).model_dump(mode='json')
        else:
            controlled_database('write', self.path, tables, LIMITS)
        if variation == 'LARGE':
            graph['catalog_release_fixture']['dimensions'][0]['entity_domain'] = ['A', 'B', 'C' + 'x' * 250]
            graph['catalog_release_fixture']['content_hash'] = content_hash('catalog_release', graph['catalog_release_fixture'])
        if variation == 'V4':
            graph['catalog_release_fixture']['dimensions'][0]['entity_domain'] = None
            graph['catalog_release_fixture']['content_hash'] = content_hash('catalog_release', graph['catalog_release_fixture'])
        self.graph = graph
        self.db = Database(root / 'state', allowed_root=root)
        self.auth = Authorizer(self.db)
        self.sessions = SessionService(self.db, 'owner1', Secrets())
        assert WorkspaceService(self.db, 'owner1').create_workspace(WorkspaceCreateInput(
            workspace_id='w_demo', label='query test', kind='synthetic_demo' if name == 'energy-demo' else 'private'), 'owner1').kind == 'ok'
        self.acl = ArtifactACL(workspace_id='w_demo', owner_actor_id='owner1', readers=['reader_a'],
                              required_metric_ids=[], required_column_ids=[], authorization_fingerprint=None)
        with self.db.transaction() as c:
            artifacts = Artifacts(self.db, c)
            artifacts.put(ConnectionSpec.model_validate(graph['connection']), self.acl)
            artifacts.put(SourceSnapshot.model_validate(graph['snapshot']), self.acl)
            for record in graph['confirmed_contracts_fixture']:
                artifacts.put(ContractRecord.model_validate(record), self.acl)
            artifacts.put(CatalogRelease.model_validate(graph['catalog_release_fixture']), self.acl)
            c.execute(update(state_models.workspaces).where(state_models.workspaces.c.workspace_id == 'w_demo')
                      .values(active_catalog_id=graph['catalog_release_fixture']['object_id']))
        self.owner_sid = self.sessions.create_session(SessionCreateInput(workspace_id=None,
                                identity_mode='local_owner'), 'owner1').value.session_file_ref
        self.policies = PolicyService(self.db, self.auth)
        policy = graph['policy_fixture']; policy['version'] = 2; policy['object_id'] = 'policy_query_test'
        policy['content_hash'] = content_hash('policy_release', policy)
        admin = self.auth.resolve_access(self.owner_sid, 'w_demo', 'admin').value
        response = self.policies.publish_policy(PolicyPublishInput(base_policy_version=1,
            policy=PolicyRelease.model_validate(policy)), admin)
        assert response.kind == 'ok', response
        self.reader_sid = self.sessions.create_session(SessionCreateInput(workspace_id='w_demo',
            identity_mode='synthetic', actor_id='reader_a'), 'owner1').value.session_file_ref if name == 'energy-demo' else None
        settings = {'timeout_ms': POSITIVE_QUERY_TIMEOUT_MS, 'max_rows': 1000, 'max_bytes': 2097152, 'threads': 1,
                    'memory_mib': 256, 'temp_mib': 256, 'concurrency': 1, 'queue_capacity': 1}
        settings.update(query_settings or {})
        self.settings = RuntimeSettings(mode='offline', host='127.0.0.1', port=8765,
            data_dir=str(root), allowed_resource_roots=[str(root)], query=settings,
            import_limits={'bytes': 16777216, 'rows': 100000, 'columns': 128},
            model={'max_attempts': 1, 'max_output_tokens': 1024, 'timeout_seconds': 10, 'providers': []})
        self.planner = Planner(QueryRepository(self.db, self.auth), 'request_query_test', self.settings.query)
        self.compiler = Compiler(self.planner, self.settings.query)
        stat = self.path.stat()
        self.resources = Resources(ResourceRecord(resource_id='res_query_file', workspace_id='w_demo', kind='duckdb',
            canonical_path=str(self.path), device_id=str(stat.st_dev), file_id=str(stat.st_ino),
            content_hash=bytes_hash(self.path.read_bytes()), registered_by='owner1', registered_at=now(), read_only=True))
        self.log = root / 'driver.jsonl'
        self.spy = DriverSpy(str(self.log), __import__('uuid').uuid4().hex, case_id=case_id)
        self.spy.lifecycle = str(root / 'lifecycle.jsonl')
        self.records = []
        def sink(record):
            self.records.append(record)
            if record.state != 'running':
                with self.db.transaction() as c:
                    Artifacts(self.db, c).put(auxiliary(record, 'execution_record', record.execution_id, 'w_demo'), self.acl)
        self.executor = QueryExecutor(self.compiler, self.resources, ResourceFiles(self.settings), root,
                                      'job_query_test', sink, driver_factory=self.spy)
        self.completed_outputs = []
        self.execution_timings = []
        execute = self.executor.execute
        def observe(bundle, context, cancellation):
            import time
            started = time.monotonic()
            try:
                answer = execute(bundle, context, cancellation)
            finally:
                self.execution_timings.append({'started': started, 'ended': time.monotonic(),
                    'timeout_ms': bundle.timeout_ms, 'child_pid': self.executor.last_child_pid,
                    'child_exit': self.executor.last_child_exit,
                    'startup_started': self.executor.last_startup_started,
                    'ready_at': self.executor.last_ready_at, 'phase': self.executor.last_phase})
            if answer.kind == 'ok':
                self.completed_outputs.append(answer.value)
            return answer
        self.executor.execute = observe
        self.token = Cancellation()

    def context(self, reader=False):
        return self.auth.resolve_access(self.reader_sid if reader else self.owner_sid, 'w_demo', 'query').value

    def prepare(self, proposal, reader=False, limit=None):
        context = self.context(reader)
        full = CatalogRelease.model_validate(self.graph['catalog_release_fixture'])
        catalog = self.auth.authorized_catalog(context, full).value
        pins = VersionPins(source_snapshot_id=full.source_snapshot_id, catalog_release_id=full.object_id,
            policy_version=context.policy_version, compiler_version='0.1.0', contract_schema_version='1.0.0', renderer_version='0.1.0')
        plan = self.planner.plan(proposal, catalog, context, pins)
        if plan.kind != 'ok': return plan, None, context
        ir = plan.value.queries[0]
        if limit is not None: ir = self.planner.limit(ir, limit)
        metadata = self.planner.repository.metadata(context, catalog, pins)
        scope = self.planner.repository.scope(context, proposal, metadata)
        compiled = self.compiler.compile(ir, catalog, scope)
        if compiled.kind == 'ok': self.spy.query_id = compiled.value.bundle.query_id
        return plan, compiled, context

    def run(self, proposal, reader=False, limit=None):
        plan, compiled, context = self.prepare(proposal, reader, limit)
        if plan.kind != 'ok': return plan
        assert compiled.kind == 'ok', compiled
        return self.executor.execute(compiled.value.bundle, context, self.token)

    def revoke(self):
        policy = dict(self.graph['policy_fixture']); policy['version'] = 3; policy['object_id'] = 'policy_revoked'
        policy['grants'] = [g for g in policy['grants'] if g['actions'] == ['admin']]
        policy['content_hash'] = content_hash('policy_release', policy)
        admin = self.auth.resolve_access(self.owner_sid, 'w_demo', 'admin').value
        answer = self.policies.publish_policy(PolicyPublishInput(base_policy_version=2,
                                policy=PolicyRelease.model_validate(policy)), admin)
        assert answer.kind == 'ok', answer
