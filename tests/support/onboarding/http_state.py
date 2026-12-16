"""Real storage SQLite, file artifacts, authorization and fresh onboarding imports.

Only synthetic session credentials stay in test memory. No ingestion/publisher
substitute or captured database is used by this harness.
"""
from pathlib import Path
import json
import shutil
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openbi.config.settings import load_settings
from openbi.domain.contracts import (
    WorkspaceCreateInput, SessionCreateInput, PolicyRelease, PolicyPublishInput,
    ResourceRegisterInput, ConnectionSpec, CatalogApproval, CatalogInspectInput,
)
from openbi.domain.hashing import bytes_hash, content_hash
from openbi.storage import Database, IngestionRepository, Artifacts
from openbi.workspace import WorkspaceService, CatalogPublisher
from openbi.policy import Authorizer, PolicyService
from openbi.policy.session import SessionService
from openbi.connections.resources import ResourceFiles, ResourceService
from openbi.onboarding.manual_confirmation import ManualConfirmation
from openbi.catalog.release import CatalogService
from openbi.api.data_admin.routes import create_router

PRODUCT = Path(__file__).resolve().parents[3]
BASE = '/api/v1/workspaces/w_demo'


class SyntheticSecrets:
    def __init__(self): self.values = {}
    def put(self, ref, credentials): self.values[ref] = credentials
    def get(self, ref): return self.values[ref]


class HTTPState:
    def __init__(self, root):
        self.root = root
        self.package = root/'package'
        shutil.copytree(PRODUCT/'samples/energy-demo', self.package)
        self.secrets = SyntheticSecrets()
        self.open_database()
        result = WorkspaceService(self.db, 'owner1').create_workspace(WorkspaceCreateInput(
            workspace_id='w_demo',label='Synthetic HTTP integration',kind='synthetic_demo'), 'owner1')
        assert result.kind == 'ok', result
        owner = self.sessions.create_session(SessionCreateInput(workspace_id=None,identity_mode='local_owner'), 'owner1')
        assert owner.kind == 'ok', owner
        self.owner_sid = owner.value.session_file_ref
        # storage rejects grants of metrics/columns before ingestion. Start with its
        # real admin-only policy; install the declared query/read grants only
        # after fresh import has registered the immutable source and contracts.
        self.policy_ready = False
        reader = self.sessions.create_session(SessionCreateInput(workspace_id='w_demo',identity_mode='synthetic',actor_id='owner1'), 'owner1')
        assert reader.kind == 'ok', reader
        self.reader_sid = reader.value.session_file_ref
        self.settings = load_settings(data_dir=str(self.db.data_dir),allowed_resource_roots=[str(root)],environ={})
        for ref, relative, kind in [('res_data','data-spec/station_day.csv','csv'),
                                  ('res_manifest','pack.yaml','manifest'),
                                  ('res_configuration','semantic/catalog.json','manifest')]:
            self.register(ref, self.package/relative, kind)
        self.configuration_refs = {('w_demo','res_manifest'): 'res_configuration'}
        self.mount()
        self.receipt = self.draft = self.approval = self.release = None

    def open_database(self):
        self.db = Database(self.root/'state',allowed_root=self.root)
        self.auth = Authorizer(self.db)
        self.sessions = SessionService(self.db,'owner1',self.secrets)

    def context(self):
        result = self.auth.resolve_access(self.owner_sid,'w_demo','admin')
        assert result.kind == 'ok', result
        return result.value

    def repository(self):
        return IngestionRepository(self.db,self.auth,self.context())

    def register(self, ref, path, kind):
        ctx = self.context()
        service = ResourceService(ResourceFiles(self.settings),IngestionRepository(self.db,self.auth,ctx))
        result = service.register_resource(ResourceRegisterInput(resource_id=ref,workspace_id='w_demo',kind=kind,
            absolute_path=str(path),expected_file_hash=bytes_hash(path.read_bytes())),ctx)
        assert result.kind == 'ok', result

    def mount(self):
        self.app = FastAPI()
        self.app.include_router(create_router(self.sessions,self.auth,settings=self.settings,
            configuration_refs=self.configuration_refs,allowed_origins=('http://testserver',)))
        self.client = self.client_for(self.owner_sid)

    def client_for(self, sid):
        client = TestClient(self.app)
        credential = self.secrets.get(sid)
        client.cookies.set('openbi_session',credential.cookie_token)
        client.headers.update({'origin':'http://testserver','x-csrf-token':credential.csrf_token})
        return client

    def connection(self):
        return ConnectionSpec(schema_version='openbi/connection_spec/v1',object_id='conn_http',workspace_id='w_demo',
            provenance={'origin':'synthetic','producer':'explicit_admin','parents':[]},kind='csv_import',
            location_ref='res_data',scope=[{'table_id':'t_energy','column_ids':['f_day','f_site','f_used','f_meter']},
                {'table_id':'t_stations','column_ids':['f_station','f_label','f_unit']}],read_only=True,sample_limit=0,egress='none')

    def imported(self):
        response = self.client.post(BASE+'/imports',json={'resource_ref':'res_data','manifest_ref':'res_manifest'})
        assert response.status_code == 201, response.text
        self.receipt = response.json()
        if not self.policy_ready:
            policy = json.loads((self.package/'pack.yaml').read_text())['policy_template']
            policy.update(object_id='pol_http',version=2)
            policy['content_hash'] = content_hash('policy_release',policy)
            result = PolicyService(self.db,self.auth).publish_policy(
                PolicyPublishInput(base_policy_version=1,policy=PolicyRelease.model_validate(policy)),self.context())
            assert result.kind == 'ok', result
            reader = self.sessions.create_session(SessionCreateInput(workspace_id='w_demo',identity_mode='synthetic',actor_id='reader_a'), 'owner1')
            assert reader.kind == 'ok', reader
            self.reader_sid = reader.value.session_file_ref
            self.policy_ready = True
        return self.receipt

    def approved(self):
        if self.receipt is None: self.imported()
        ctx = self.context(); repo = IngestionRepository(self.db,self.auth,ctx)
        inspected = CatalogService(repo,CatalogPublisher(self.db,self.auth)).inspect_catalog(
            CatalogInspectInput(draft_id=self.receipt['catalog_draft_id']),ctx)
        assert inspected.kind == 'ok' and inspected.value.diagnostics == [], inspected
        self.draft = inspected.value.draft
        contracts = inspected.value.contracts
        result = ManualConfirmation(repo).confirm_catalog(CatalogApproval(draft_id=self.draft.draft_id,
            draft_hash=self.draft.content_hash,contract_ids=self.draft.contract_ids,
            evidence_ids=sorted({ref.evidence_id for c in contracts for ref in c.evidence}),decision='confirm',
            note='Explicit independent review of names, units and coverage'),ctx)
        assert result.kind == 'ok', result
        self.approval = result.value
        return {'draft_id':self.draft.draft_id,'confirmation_id':self.approval.confirmation_id,
                'base_catalog_release_id':None}

    def published(self):
        body = self.approved()
        response = self.client.post(BASE+'/catalog/releases',json=body)
        assert response.status_code == 201, response.text
        self.release = response.json()
        return self.release

    def artifact(self, kind, identifier, expected):
        with self.db.transaction(write=False) as c:
            return Artifacts(self.db,c).get('w_demo',kind,identifier,expected)

    def close(self):
        self.client.close()
        self.db.close()
