"""Explicit composition root. Trusted Python dependencies are never selected by HTTP."""
from contextlib import asynccontextmanager
from dataclasses import dataclass
from collections.abc import Callable
from threading import Thread, Event
import socket
from fastapi import FastAPI, APIRouter
from fastapi.exceptions import RequestValidationError
from openbi.config.settings import RuntimeSettings
from openbi.api.health.routes import HealthState, create_router as health_router
from openbi.api.state.session_routes import create_router as session_router, failure
from openbi.api.state.document_routes import create_router as document_router
from openbi.api.requests.routes import create_router as request_router
from openbi.domain.errors import http_status
from openbi.policy.session import SessionService
from openbi.workspace import VersionService, BindingService
from openbi.storage.errors import StateError
from openbi.application.service import RequestService


@dataclass(frozen=True)
class ApplicationDependencies:
    requests: RequestService
    sessions: SessionService
    versions: VersionService
    bindings: BindingService
    data_router: APIRouter | None = None
    query_router: APIRouter | None = None
    initialize: Callable[[], None] | None = None
    shutdown: Callable[[], None] | None = None
    admin_socket: object | None = None


def create_app(*, settings: RuntimeSettings, root_guard=None, instance_nonce: str | None = None,
               instance_id: str | None = None, bootstrap_file_ref: str | None = None,
               dependencies: ApplicationDependencies | None = None, demo_mode: bool = False) -> FastAPI:
    settings = RuntimeSettings.from_mapping(settings.model_dump(mode='json'))
    if demo_mode and (settings.mode != 'offline' or settings.host != '127.0.0.1'
                      or settings.model.providers or dependencies is not None):
        raise StateError('config_conflict')
    installation = None
    if dependencies is None:
        from openbi.application.assembly import default_dependencies
        dependencies, installation = default_dependencies(settings, root_guard, instance_nonce,
                                                              instance_id, bootstrap_file_ref, demo_mode=demo_mode)
    service = dependencies.requests
    if service.settings != settings:
        raise StateError('config_conflict')
    if root_guard is not None:
        service.root_guard = root_guard
    gateway = service.proposals.gateway
    health = HealthState(mode='live' if settings.mode == 'live' and gateway.configured() else 'offline',
                         model_configured=gateway.configured())
    def unavailable():
        health.accepting = health.storage_available = False
    service.on_unavailable = unavailable
    stopped = Event()
    ipc_thread = None

    def ipc_loop():
        channel = dependencies.admin_socket
        channel.socket.settimeout(0.2)
        while not stopped.is_set():
            try:
                channel.handle_once()
            except socket.timeout:
                continue
            except OSError:
                if not stopped.is_set():
                    health.accepting = False
                return

    @asynccontextmanager
    async def lifespan(app):
        nonlocal ipc_thread
        try:
            service.guard()
            if dependencies.initialize:
                dependencies.initialize()
            service.start()
            if dependencies.admin_socket is not None:
                ipc_thread = Thread(target=ipc_loop, name='openbi-admin', daemon=False)
                ipc_thread.start()
            health.initialized = health.accepting = True
            yield
        finally:
            health.accepting = False
            stopped.set()
            if dependencies.admin_socket is not None:
                dependencies.admin_socket.close()
            if ipc_thread is not None:
                # onboarding's import preparation has a 60-second total deadline.
                # Drain an accepted administrative operation before closing its DB.
                ipc_thread.join(timeout=70)
                if ipc_thread.is_alive():
                    raise StateError('not_ready')
            try:
                service.close()
            finally:
                thread = service.scheduler.thread
                if dependencies.shutdown and (thread is None or not thread.is_alive()):
                    dependencies.shutdown()

    app = FastAPI(title='ContractBI', version='0.2.0', lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.health = health
    app.state.services = dependencies
    app.state.installation = installation
    app.include_router(health_router(health))
    origin = 'http://' + settings.host + ':' + str(settings.port)
    app.include_router(session_router(dependencies.sessions, allowed_origins=(origin,)))
    app.include_router(document_router(dependencies.sessions, service.auth, dependencies.versions, dependencies.bindings))
    if dependencies.data_router is not None:
        app.include_router(dependencies.data_router)
    if dependencies.query_router is not None:
        app.include_router(dependencies.query_router)
    app.include_router(request_router(service, dependencies.sessions, allowed_origins=(origin,)))
    if demo_mode:
        from openbi.api.demo import create_router as demo_router
        app.include_router(demo_router(installation, allowed_origins=(origin,)))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        return failure('invalid_contract', 422)

    @app.exception_handler(StateError)
    async def state_error(request, error):
        return failure(error.code, http_status(error.code, object_lookup=request.method == 'GET'))

    return app
