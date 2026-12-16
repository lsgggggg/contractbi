"""Trusted default installation: owner services, private credentials and tiny inputs."""
from importlib.resources import files
import json
import os
from pathlib import Path
import secrets
from tempfile import NamedTemporaryFile

from sqlalchemy import select
from fastapi import Request
from openbi.api.state.admin_ipc import AdminDispatcher, AdminSocket
from openbi.api.state.session_routes import COOKIE_NAME
from openbi.api.data_admin.routes import DataAdministration, create_router as data_router
from openbi.api.query.routes import create_router as query_router
from openbi.catalog.metrics import parse_configuration
from openbi.catalog.release import CatalogService
from openbi.connections.resources import ResourceFiles, ResourceService
from openbi.connections.errors import IngestionError
from openbi.domain.contracts import (ID, WorkspaceCreateInput, SessionCreateInput, ResourceRegisterInput,
    ImportInput, CatalogInspectInput, CatalogApproval, CatalogPublishInput, PolicyPublishInput,
    PolicyRelease, RequestProposal, ResourceRecord, ConfirmationRecord)
from openbi.domain.hashing import bytes_hash, content_hash, canonical_json
from openbi.models.gateway import ModelGateway
from openbi.onboarding.import_service import ImportService
from openbi.onboarding.manual_confirmation import ManualConfirmation
from openbi.policy import Authorizer, PolicyService
from openbi.policy.identity import InstallationIdentity, PermissionGate
from openbi.policy.session import SessionService, FileSecretStore
from openbi.runtime.preflight import check_paths
from openbi.storage import Artifacts, Database, IngestionRepository, Workspaces, models
from openbi.storage.errors import StateError, service
from openbi.workspace import WorkspaceService, CatalogPublisher, VersionService, BindingService
from openbi.understanding.proposal import ProposalService
from .query_services import RealQueryServices
from .service import RequestService, successful
from .configuration_bindings import read_configuration_bindings
from .demo import SHOWCASE, showcase_policy, showcase_proposals

OWNER = 'owner1'
WORKSPACE = 'w_demo'
CONFIGURATIONS = {(WORKSPACE, 'res_manifest'): 'res_configuration'}


def builtin_pack(demo_mode=False):
    pack = 'energy-showcase' if demo_mode else 'energy-demo'
    # C2 packages the same onboarding-owned inputs here. Source development also works
    # from an unrelated cwd; neither HTTP nor text chooses the installation pack.
    packaged = files('openbi').joinpath('assets', 'samples', pack)
    if packaged.joinpath('pack.yaml').is_file():
        return packaged
    source = Path(__file__).resolve().parents[3] / 'samples' / pack
    if source.is_dir() and source.resolve() == source:
        return source
    raise StateError('missing_prerequisite')


class Administration:
    """A fresh storage repository for each current, verified administrative context."""
    def __init__(self, database, authorizer, settings, configurations):
        self.db, self.auth = database, authorizer
        self.files = ResourceFiles(settings)
        self.configurations = dict(configurations)

    def services(self, context, manifest_ref=None):
        repository = IngestionRepository(self.db, self.auth, context)
        configuration = None
        if manifest_ref is not None:
            ref = self.configurations.get((context.workspace_id, manifest_ref))
            if ref is None:
                raise StateError('missing_prerequisite')
            record = repository.resource(context.workspace_id, ref)
            if record.kind != 'manifest':
                raise StateError('invalid_contract')
            raw, _ = self.files.read(Path(record.canonical_path), record)
            configuration = parse_configuration(raw)
        return DataAdministration(ResourceService(self.files, repository),
            ImportService(repository, self.files, configuration),
            CatalogService(repository, CatalogPublisher(self.db, self.auth)),
            ManualConfirmation(repository))

    @property
    def operations(self):
        def handler(operation):
            @service
            def run(request, context):
                try:
                    with self.db.lock:
                        return self.services(context, request.manifest_ref if operation == 'data.import' else None
                                             ).operations[operation](request, context)
                except IngestionError as error:
                    raise StateError(error.code) from None
            return run
        return {key: handler(key) for key in ('resource.register', 'data.import', 'catalog.inspect',
                                             'catalog.confirm', 'catalog.publish')}


class SnapshotResources:
    """Bind committed analysis hashes once; ResourceFiles rechecks every execution."""
    def __init__(self, installation):
        self.installation = installation
        self.records = {}

    def resolve(self, snapshot, connection):
        key = (snapshot.workspace_id, snapshot.object_id, connection.object_id)
        if snapshot.connection_id != connection.object_id or snapshot.workspace_id != connection.workspace_id:
            raise StateError('invalid_bindings')
        with self.installation.db.lock:
            if key not in self.records:
                context = self.installation.context(snapshot.workspace_id)
                repository = IngestionRepository(self.installation.db, self.installation.auth, context)
                if repository.snapshot(context.workspace_id, snapshot.object_id) != snapshot:
                    raise StateError('stale_source')
                from openbi.storage.ingestion import analysis_key
                # The expected hash comes from committed storage content, never a
                # second unvalidated path read after analysis_path returned.
                data = repository.content(context.workspace_id, analysis_key(snapshot.object_id))
                digest = bytes_hash(data)
                path = repository.analysis_path(context.workspace_id, snapshot.object_id)
                if not any(path.is_relative_to(root) for root in self.installation.administration.files.roots):
                    # Strict installs authorize only run inputs. Stage the exact
                    # committed storage analysis bytes there; retain the original
                    # Settings roots and ResourceFiles checks for the executor.
                    path = self.installation.inputs / 'analysis' / snapshot.workspace_id / (snapshot.object_id + '.duckdb')
                    self.installation.prepare_input(path, data)
                stat = path.stat()
                record = ResourceRecord(resource_id=snapshot.object_id, workspace_id=context.workspace_id,
                    kind='duckdb', canonical_path=str(path), device_id=str(stat.st_dev), file_id=str(stat.st_ino),
                    content_hash=digest, registered_by=OWNER, registered_at=snapshot.captured_at, read_only=True)
                self.installation.administration.files.read(path, record)
                self.records[key] = record
            return self.records[key]


class Installation:
    def __init__(self, settings, root_guard, nonce, instance_id=None, bootstrap_file_ref=None, *, demo_mode=False):
        self.settings = settings
        self.demo_mode = demo_mode
        self.workspace_id = SHOWCASE if demo_mode else WORKSPACE
        self.instance_id = instance_id
        self.bootstrap_file_ref = bootstrap_file_ref
        self.guard = root_guard
        self.directory = Path(settings.data_dir)
        self.directory.mkdir(mode=0o700, exist_ok=True)
        self.guard.add(self.directory)
        PermissionGate().require(self.directory)
        from openbi.runtime.demo import LOCK_NAME, check_data_mode, runtime_lock
        check_data_mode(self.directory, demo_mode)
        if demo_mode and not (self.directory / LOCK_NAME).exists():
            # Direct native create_app callers do not use the launcher.
            with runtime_lock(self.directory):
                pass
        self.db = Database(self.directory, allowed_root=self.directory)
        self.channel = None
        try:
            self.auth = Authorizer(self.db)
            self.secrets = FileSecretStore(self.db)
            self.sessions = SessionService(self.db, OWNER, self.secrets)
            self.workspaces = WorkspaceService(self.db, OWNER)
            self.policies = PolicyService(self.db, self.auth)
            self.admin_ref = None
            self.configurations = {(self.workspace_id, 'res_manifest'): 'res_configuration'} if demo_mode else dict(CONFIGURATIONS)
            for key, ref in read_configuration_bindings(self.directory).items():
                if key in self.configurations and self.configurations[key] != ref:
                    raise StateError('config_conflict')
                self.configurations[key] = ref
            self.administration = Administration(self.db, self.auth, settings, self.configurations)
            # Use the administrator's existing same-device root. Strict P1 roots
            # are run inputs beside data_dir; never add data_dir to Settings.
            pack_name = 'energy-showcase' if demo_mode else 'energy-demo'
            preferred = self.directory / 'inputs' / pack_name
            roots = self.administration.files.roots
            self.inputs = preferred if any(preferred.is_relative_to(root) for root in roots) else roots[0] / 'builtin' / pack_name
            settings.authorize_resource(self.inputs / 'pack.yaml')
            self.identity = InstallationIdentity(OWNER, nonce or secrets.token_hex(24))
            dispatcher = AdminDispatcher(self.identity, self.workspaces, self.sessions, self.policies, self.auth,
                                         handlers=self.administration.operations)
            self.channel = AdminSocket(self.db, dispatcher)
            from openbi.runtime.lifecycle import socket_identity
            self.socket_identity = socket_identity(self.directory)
        except BaseException:
            if self.channel is not None:
                self.channel.close()
            self.db.close()
            raise

    def context(self, workspace_id=None):
        # Installer credentials are private capabilities. Expiry does not
        # invalidate already bound immutable files or borrow a querying actor.
        credentials = self.secrets.get(self.admin_ref)
        try:
            self.sessions.authenticate(credentials.cookie_token)
        except StateError:
            self.admin_ref = successful(self.sessions.create_session(SessionCreateInput(workspace_id=None,
                identity_mode='local_owner'), OWNER)).session_file_ref
            from openbi.runtime.lifecycle import write_private
            write_private(self.db.guard.inside(self.secrets.directory / 'installation.json'),
                          {'admin_session_ref': self.admin_ref})
        return successful(self.auth.resolve_access(self.admin_ref, workspace_id or self.workspace_id, 'admin'))

    def install_inputs(self):
        source = builtin_pack(self.demo_mode)
        manifest = json.loads(source.joinpath('pack.yaml').read_text())
        paths = ['pack.yaml', 'semantic/catalog.json', manifest['provenance']['attribution_ref'],
                 *(row['relative_path'] for row in manifest['files']), *manifest['scenario_refs']]
        for relative in paths:
            rel = Path(relative)
            if rel.is_absolute() or '..' in rel.parts:
                raise StateError('invalid_contract')
            target = self.inputs / rel
            # Source scenarios carry independent test answers; installation only
            # consumes their explicit proposal inputs, never expected results.
            data = source.joinpath(relative).read_bytes()
            if relative in manifest['scenario_refs']:
                scenario = json.loads(data)
                data = canonical_json({'scenario_id': scenario['scenario_id'], 'proposal': scenario['proposal']})
            self.prepare_input(target, data)
        return manifest

    def prepare_input(self, target, data):
        if Path(self.settings.authorize_resource(target)) != target:
            raise StateError('unsafe_data_dir')
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        PermissionGate().require(target.parent)
        self.guard.add(target.parent)
        if not target.exists():
            # Publish only complete bytes. A killed process can leave a staging
            # file, but never a partial canonical input that prevents a restart.
            with NamedTemporaryFile(dir=target.parent, prefix='.input-', delete=False) as output:
                staged = Path(output.name)
                try:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                    try:
                        os.link(staged, target)
                    except FileExistsError:
                        pass
                    directory_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                finally:
                    staged.unlink(missing_ok=True)
        checked, _ = self.administration.files.read(target)
        if bytes_hash(checked) != bytes_hash(data):
            raise StateError('stale_source')

    def initialize(self):
        self.guard.verify()
        manifest = self.install_inputs()
        successful(self.workspaces.create_workspace(WorkspaceCreateInput(workspace_id=self.workspace_id,
            label='Energy showcase' if self.demo_mode else 'Energy tiny demo', kind='synthetic_demo'), OWNER))
        self.initialize_admin()
        self.initialize_catalog(manifest)
        if not self.demo_mode:
            self.initialize_bootstrap()
        self.guard.verify()

    def initialize_admin(self):
        # Installation credentials remain in storage's real private store. This
        # reference is stable across restart; no query/user session is impersonated.
        metadata = self.db.guard.inside(self.secrets.directory / 'installation.json')
        if metadata.exists():
            stat = metadata.stat()
            if stat.st_mode & 0o077 or stat.st_uid != os.geteuid() or PermissionGate.acl_state(metadata)['status'] != 'empty':
                raise StateError('unsafe_data_dir')
            value = json.loads(metadata.read_text())
            if set(value) != {'admin_session_ref'}:
                raise StateError('invalid_contract')
            credentials = self.secrets.get(value['admin_session_ref'])
            try:
                self.admin_ref = self.sessions.authenticate(credentials.cookie_token)
            except StateError:
                self.admin_ref = None
        if self.admin_ref is None:
            self.admin_ref = successful(self.sessions.create_session(SessionCreateInput(workspace_id=None,
                identity_mode='local_owner'), OWNER)).session_file_ref
            from openbi.runtime.lifecycle import write_private
            write_private(metadata, {'admin_session_ref': self.admin_ref})

    def initialize_catalog(self, manifest):
        workspace_id = self.workspace_id
        context = self.context()
        for ref, relative, kind in [('res_data', 'data-spec/station_day.csv', 'csv'),
                                   ('res_manifest', 'pack.yaml', 'manifest'),
                                   ('res_configuration', 'semantic/catalog.json', 'manifest')]:
            target = self.inputs / relative
            # Registration is idempotent in storage; timestamps are not re-created.
            repo = IngestionRepository(self.db, self.auth, context)
            try:
                record = repo.resource(workspace_id, ref)
            except IngestionError as error:
                if error.code != 'access_denied':
                    raise
                record = None
            if record is None:
                successful(self.administration.services(context).resources.register_resource(ResourceRegisterInput(
                    resource_id=ref, workspace_id=workspace_id, kind=kind, absolute_path=str(target),
                    expected_file_hash=bytes_hash(target.read_bytes())), context))
            else:
                self.administration.files.read(target, record)
        imported = successful(self.administration.services(context, 'res_manifest').imports.import_data(
            ImportInput(resource_ref='res_data', manifest_ref='res_manifest'), context))
        with self.db.transaction(write=False) as connection:
            workspace = Workspaces(connection).get(workspace_id)
            active_policy = self.auth.policy(connection, workspace_id) if self.demo_mode else None
        if self.demo_mode:
            expected = showcase_policy(manifest['policy_template'], OWNER)
            self.demo_policy = expected
            if workspace.policy_version == 1 and workspace.active_catalog_id is None:
                self.publish_policy(expected, workspace.policy_version, context)
                context = self.context()
            elif active_policy != expected:
                raise StateError('stale_authorization')
        elif workspace.active_catalog_id is None:
            raw = dict(manifest['policy_template'])
            raw.update(object_id='policy_energy_installation_' + str(workspace.policy_version + 1),
                       version=workspace.policy_version + 1)
            raw['content_hash'] = content_hash('policy_release', raw)
            self.publish_policy(PolicyRelease.model_validate(raw), workspace.policy_version, context)
            context = self.context()
        if workspace.active_catalog_id is None:
            self.publish_catalog(imported.catalog_draft_id, context)

    def publish_policy(self, policy, base_version, context):
        successful(self.policies.publish_policy(PolicyPublishInput(base_policy_version=base_version,
            policy=policy), context))

    def publish_catalog(self, draft_id, context):
        services = self.administration.services(context)
        review = successful(services.catalog.inspect_catalog(CatalogInspectInput(draft_id=draft_id), context))
        if review.diagnostics:
            raise StateError('invalid_contract')
        approval = CatalogApproval(draft_id=review.draft.draft_id, draft_hash=review.draft.content_hash,
            contract_ids=review.draft.contract_ids,
            evidence_ids=sorted({e.evidence_id for c in review.contracts for e in c.evidence}),
            decision='confirm', note='Trusted installation approval of shipped energy definitions and coverage')
        confirmation_id = self.existing_confirmation(approval) if self.demo_mode else None
        if confirmation_id is None:
            confirmation = successful(services.confirmations.confirm_catalog(approval, context))
            confirmation_id = confirmation.confirmation_id
        successful(services.catalog.publish_catalog_request(CatalogPublishInput(draft_id=draft_id,
            confirmation_id=confirmation_id, base_catalog_release_id=None), context))

    def existing_confirmation(self, approval):
        # A restart between confirmation and publication reuses the first
        # committed decision. The publisher rechecks the approval and its hash.
        with self.db.transaction(write=False) as connection:
            rows = models.artifacts
            artifacts = Artifacts(self.db, connection)
            ids = connection.execute(select(rows.c.artifact_id).where(rows.c.workspace_id == self.workspace_id,
                rows.c.kind == 'confirmation_record', rows.c.available == 1).order_by(rows.c.artifact_id))
            for identifier in ids.scalars():
                record = artifacts.get(self.workspace_id, 'confirmation_record', identifier, ConfirmationRecord)
                if record.approved_by == OWNER and record.approval == approval:
                    return identifier
        return None

    def showcase_catalog_id(self):
        with self.db.transaction(write=False) as connection:
            release = Workspaces(connection).get(SHOWCASE).active_catalog_id
            if self.auth.policy(connection, SHOWCASE) != self.demo_policy:
                raise StateError('stale_authorization')
        if release is None:
            raise StateError('not_ready')
        return release

    def initialize_bootstrap(self):
        try:
            self.sessions.provision_bootstrap()
        except StateError as error:
            # storage deliberately refuses to provision a second token after exchange.
            stored = self.secrets.read_bootstrap()
            if error.code != 'access_denied' or not stored or stored['issued_session_id'] is None:
                raise
        if self.bootstrap_file_ref is not None:
            from pydantic import TypeAdapter
            from openbi.runtime.lifecycle import write_private
            TypeAdapter(ID).validate_python(self.bootstrap_file_ref)
            write_private(self.db.guard.inside(self.secrets.directory / 'bootstrap-reference.json'),
                          {'bootstrap_file_ref': self.bootstrap_file_ref, 'instance_id': self.instance_id})

    def shutdown(self):
        try:
            if self.channel is not None:
                self.channel.close()
                from openbi.runtime.lifecycle import remove_owned_socket
                remove_owned_socket(self.directory, self.socket_identity)
        finally:
            self.db.close()


def default_dependencies(settings, root_guard=None, instance_nonce=None,
                         instance_id=None, bootstrap_file_ref=None, *, demo_mode=False):
    from openbi.api.app import ApplicationDependencies
    guard = root_guard or check_paths(settings)[0]
    installation = Installation(settings, guard, instance_nonce, instance_id, bootstrap_file_ref, demo_mode=demo_mode)
    try:
        # Only process credentials named by the frozen administrator secret_ref
        # enter the gateway. No filesystem discovery and no .env reading.
        credential = lambda ref: None if demo_mode else os.environ.get('OPENBI_MODEL_KEY_' + ref.upper())
        source = builtin_pack(demo_mode)
        manifest = json.loads(source.joinpath('pack.yaml').read_text())
        scenarios = {row['scenario_id']: RequestProposal.model_validate(row['proposal']) for row in
                     (json.loads(source.joinpath(relative).read_text()) for relative in manifest['scenario_refs'])}
        if demo_mode:
            scenarios.update(showcase_proposals())
        proposals = ProposalService(ModelGateway(settings.model, credential), scenarios)
        # DuckDB spill may contain rows: keep it behind the real state privacy gate.
        # Construction logs, pycache and tool temporaries remain externally routed.
        run_dir = installation.directory / 'query-work'
        if not run_dir.is_absolute() or run_dir.resolve() != run_dir:
            raise StateError('unsafe_data_dir')
        run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        PermissionGate().require(run_dir)
        guard.add(run_dir)
        resources = SnapshotResources(installation)
        factory = RealQueryServices(installation.db, installation.auth, settings, resources,
            ResourceFiles(settings), run_dir, lambda context, job, record: requests.record_execution(context, job, record))
        requests = RequestService(installation.db, installation.auth, settings, factory, proposals, root_guard=guard)
        def initialize():
            installation.initialize()
            from openbi.domain.contracts import SourceSnapshot, ConnectionSpec
            with installation.db.transaction(write=False) as transaction:
                graph = Artifacts(installation.db, transaction).graph(installation.workspace_id)
                snapshots = [SourceSnapshot.model_validate(value) for value in graph
                             if value.get('schema_version') == 'openbi/source_snapshot/v1']
                connections = {value['object_id']: ConnectionSpec.model_validate(value) for value in graph
                               if value.get('schema_version') == 'openbi/connection_spec/v1'}
            for snapshot in snapshots:
                resources.resolve(snapshot, connections[snapshot.connection_id])
        def access(request: Request, workspace_id: ID):
            ref = installation.sessions.authenticate(request.cookies.get(COOKIE_NAME, ''))
            return successful(installation.auth.resolve_access(ref, workspace_id, 'read'))
        origin = 'http://' + settings.host + ':' + str(settings.port)
        dependencies = ApplicationDependencies(requests, installation.sessions,
            VersionService(installation.db, installation.auth), BindingService(installation.db, installation.auth),
            data_router(installation.sessions, installation.auth, settings=settings,
                        configuration_refs=installation.configurations, allowed_origins=(origin,)),
            query_router(installation.db, installation.auth, access), initialize, installation.shutdown,
            installation.channel)
        return dependencies, installation
    except BaseException:
        installation.channel.close()
        installation.shutdown()
        raise
