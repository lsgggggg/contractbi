"""Frozen onboarding HTTP operations and the separate protected administration IPC."""
from dataclasses import dataclass
from collections.abc import Mapping
from pathlib import Path
from fastapi import APIRouter, Request
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse
from openbi.domain.contracts import (
    ID, AuthorizedCatalog, ConnectionSpec, ConnectionReceipt, SourceSnapshot,
    ImportInput, ImportReceipt, CatalogPublishInput, CatalogRelease,
)
from openbi.domain.errors import http_status
from openbi.domain.semantics import ContractViolation
from openbi.config.settings import RuntimeSettings
from openbi.storage import IngestionRepository, Artifacts, Workspaces
from openbi.storage.errors import StateError
from openbi.workspace import CatalogPublisher
from openbi.api.state.session_routes import COOKIE_NAME, check_origin, failure, error_responses
from openbi.connections.errors import IngestionError, require
from openbi.connections.resources import ResourceFiles
from openbi.connections.service import ConnectionService
from openbi.catalog.metrics import parse_configuration
from openbi.catalog.release import CatalogService
from openbi.connections.resources import ResourceService
from openbi.onboarding.import_service import ImportService
from openbi.onboarding.manual_confirmation import ManualConfirmation


@dataclass(frozen=True)
class DataAdministration:
    resources: ResourceService
    imports: ImportService
    catalog: CatalogService
    confirmations: ManualConfirmation

    @property
    def operations(self):
        return {
            'resource.register': self.resources.register_resource,
            'data.import': self.imports.import_data,
            'catalog.inspect': self.catalog.inspect_catalog,
            'catalog.confirm': self.confirmations.confirm_catalog,
            'catalog.publish': self.catalog.publish_catalog_request,
        }


class DataRoute(APIRoute):
    """Return only registered safe errors, including request validation failures."""
    def get_route_handler(self):
        original = super().get_route_handler()
        async def handler(request):
            try:
                return await original(request)
            except (RequestValidationError, ValidationError):
                return failure('invalid_contract', 422)
            except (StateError, IngestionError, ContractViolation) as error:
                status = http_status(error.code, object_lookup=getattr(error, 'object_lookup', False))
                # Reads do not advertise a stale-context 409: a fresh current
                # authorization refusal is 403; stale source/storage is 503.
                if status not in self.responses:
                    status = 403 if error.code == 'stale_authorization' else 503
                return failure(error.code, status)
            except (OSError, SQLAlchemyError):
                return failure('storage_unavailable', 503)
        return handler


def create_router(sessions, authorizer, *, settings: RuntimeSettings,
                  configuration_refs: Mapping[tuple[str, str], str],
                  allowed_origins=('http://127.0.0.1:18080',)) -> APIRouter:
    """Explicit mounting port; configuration references come from trusted setup.

    Keys are (workspace_id, manifest_ref), values registered configuration IDs.
    No input body selects a configuration path. storage repositories are constructed
    from the current request context; no context is shared across requests.
    """
    if sessions.db is not authorizer.db:
        raise ValueError('data routes require one authorization database')
    database = sessions.db
    files = ResourceFiles(settings)
    configurations = dict(configuration_refs)
    router = APIRouter(prefix='/api/v1/workspaces/{workspace_id}', route_class=DataRoute)

    def context(request, workspace_id, action, *, mutation=False):
        if request.query_params:
            raise StateError('invalid_contract')
        csrf = None
        if mutation:
            check_origin(request, allowed_origins)
            csrf = request.headers.get('x-csrf-token')
            if not csrf:
                raise StateError('access_denied')
        session = sessions.authenticate(request.cookies.get(COOKIE_NAME, ''), csrf=csrf)
        with database.transaction(write=False) as connection:
            try:
                Workspaces(connection).get(workspace_id)
            except StateError as error:
                raise StateError(error.code, object_lookup=True) from error
        result = authorizer.resolve_access(session, workspace_id, action)
        if result.kind == 'error':
            raise StateError(result.error.code)
        if action == 'admin' and result.value.identity_mode != 'local_owner':
            raise StateError('access_denied')
        return result.value

    def lookup(operation):
        try:
            return operation()
        except (IngestionError, StateError) as error:
            raise StateError(error.code, object_lookup=error.code == 'access_denied') from error

    def respond(result, status=200):
        if result.kind == 'error':
            raise StateError(result.error.code)
        return response(result.value, status)

    def response(value, status):
        result = JSONResponse(value.model_dump(mode='json'), status_code=status)
        result.headers['Cache-Control'] = 'no-store'
        return result

    @router.get('/catalog/releases/{id}', response_model=AuthorizedCatalog, operation_id='catalog_read',
        status_code=200, responses=error_responses(403,404,422,503),
        openapi_extra={'x-openbi-auth': {'mode':'session_current_acl','action':'read',
            'cookie':True,'csrf':False,'host_origin':False},
            'x-openbi-privacy':'Only current authorized metric/dimension/column projection'})
    def catalog_read(workspace_id: ID, id: ID, request: Request):
        with database.lock:
            ctx = context(request, workspace_id, 'read')
            with database.transaction(write=False) as connection:
                catalog = lookup(lambda: Artifacts(database, connection).get(
                    workspace_id, 'catalog_release', id, CatalogRelease))
            return respond(authorizer.authorized_catalog(ctx, catalog, action='read'))

    @router.post('/connections', response_model=ConnectionReceipt, operation_id='connection_create',
        status_code=201, responses=error_responses(403,404,409,422,503),
        openapi_extra={'x-openbi-auth': {'mode':'session_local_admin','action':'admin',
            'cookie':True,'csrf':True,'host_origin':True},
            'x-openbi-privacy':'Pre-registered resource reference only; no arbitrary path/URL/DSN or secret content'})
    def connection_create(workspace_id: ID, body: ConnectionSpec, request: Request):
        with database.lock:
            ctx = context(request, workspace_id, 'admin', mutation=True)
            require(body.workspace_id == workspace_id, 'connection workspace', 'access_denied')
            repository = IngestionRepository(database, authorizer, ctx)
            lookup(lambda: repository.resource(workspace_id, body.location_ref))
            return respond(ConnectionService(repository, files).create_connection(body, ctx), 201)

    @router.get('/sources/{id}/snapshots/{snapshot_id}', response_model=SourceSnapshot,
        operation_id='source_snapshot_read', status_code=200, responses=error_responses(403,404,422,503),
        openapi_extra={'x-openbi-auth': {'mode':'session_local_admin','action':'admin',
            'cookie':True,'csrf':False,'host_origin':False},
            'x-openbi-privacy':'Admin approved scope projection; physical mapping never ordinary QueryEvidence'})
    def source_snapshot_read(workspace_id: ID, id: ID, snapshot_id: ID, request: Request):
        with database.lock:
            ctx = context(request, workspace_id, 'admin')
            repository = IngestionRepository(database, authorizer, ctx)
            source = lookup(lambda: repository.snapshot(workspace_id, snapshot_id))
            # A source is identified by its registered connection; snapshots
            # bind that connection and their own immutable ID independently.
            if id != source.connection_id:
                raise StateError('access_denied', object_lookup=True)
            with database.transaction(write=False) as connection:
                spec = lookup(lambda: Artifacts(database, connection).get(
                    workspace_id, 'connection_spec', source.connection_id, ConnectionSpec))
            scope = {entry.table_id: set(entry.column_ids) for entry in spec.scope}
            tables = [table.model_copy(update={
                'columns': [column for column in table.columns if column.column_id in scope[table.table_id]],
                'primary_key': [column for column in table.primary_key if column in scope[table.table_id]]})
                for table in source.tables if table.table_id in scope]
            return response(source.model_copy(update={'tables': tables}), 200)

    @router.post('/imports', response_model=ImportReceipt, operation_id='data_import',
        status_code=201, responses=error_responses(403,404,409,422,503),
        openapi_extra={'x-openbi-auth': {'mode':'session_local_admin','action':'admin',
            'cookie':True,'csrf':True,'host_origin':True},
            'x-openbi-privacy':'Data and manifest both pre-registered; no scripts, remote URL or arbitrary upload-path evaluation'})
    def data_import(workspace_id: ID, body: ImportInput, request: Request):
        with database.lock:
            ctx = context(request, workspace_id, 'admin', mutation=True)
            repository = IngestionRepository(database, authorizer, ctx)
            lookup(lambda: repository.resource(workspace_id, body.resource_ref))
            lookup(lambda: repository.resource(workspace_id, body.manifest_ref))
            configuration_id = configurations.get((workspace_id, body.manifest_ref))
            require(configuration_id is not None, 'explicit configuration registration')
            resource = lookup(lambda: repository.resource(workspace_id, configuration_id))
            require(resource.kind == 'manifest', 'configuration resource kind')
            raw, _ = files.read(Path(resource.canonical_path), resource)
            return respond(ImportService(repository, files, parse_configuration(raw)).import_data(body, ctx), 201)

    @router.post('/catalog/releases', response_model=CatalogRelease, operation_id='catalog_publish',
        status_code=201, responses=error_responses(403,404,409,422,503),
        openapi_extra={'x-openbi-auth': {'mode':'session_local_admin','action':'admin',
            'cookie':True,'csrf':True,'host_origin':True},
            'x-openbi-privacy':'Verified immutable draft/confirmation/hash plus base CAS; HTTP published release differs from internal PublishReceipt'})
    def catalog_publish(workspace_id: ID, body: CatalogPublishInput, request: Request):
        with database.lock:
            ctx = context(request, workspace_id, 'admin', mutation=True)
            repository = IngestionRepository(database, authorizer, ctx)
            lookup(lambda: repository.draft(workspace_id, body.draft_id))
            lookup(lambda: repository.confirmation(workspace_id, body.confirmation_id))
            result = CatalogService(repository, CatalogPublisher(database, authorizer)).publish_catalog_request(body, ctx)
            if result.kind == 'error':
                raise StateError(result.error.code)
            with database.transaction(write=False) as connection:
                authorizer.current(connection, ctx, 'admin')
                release = Artifacts(database, connection).get(workspace_id, 'catalog_release',
                    result.value.catalog_release_id, CatalogRelease)
            return response(release, 201)

    for route in router.routes:
        route.openapi_extra['x-openbi-owner'] = 'onboarding'
    return router
