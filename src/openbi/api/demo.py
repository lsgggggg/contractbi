"""Loopback-only showcase bootstrap and credential exchange."""
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, StrictStr
from starlette.responses import JSONResponse

from openbi.api.state.session_routes import COOKIE_NAME, SafeRoute, check_origin, set_session
from openbi.application.demo import ACTORS, DEFAULT_ACTOR, DEFAULT_BOARD, PERSONAS, PRESETS, SHOWCASE
from openbi.storage.errors import StateError


class DemoSessionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    actor_id: StrictStr


class DemoRoute(SafeRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def no_store(request):
            response = await handler(request)
            response.headers['Cache-Control'] = 'no-store'
            return response

        return no_store


def create_router(installation, *, allowed_origins):
    # Showcase endpoints are outside the versioned production HTTP registry.
    router = APIRouter(prefix='/api/v1/demo', route_class=DemoRoute, include_in_schema=False)

    def require_origin(request):
        if len(request.headers.getlist('host')) != 1 or len(request.headers.getlist('origin')) > 1:
            raise StateError('access_denied')
        check_origin(request, allowed_origins, browser_same_origin_get=True)

    @router.get('/bootstrap')
    def bootstrap(request: Request):
        require_origin(request)
        return JSONResponse({
            'enabled': True, 'mode': 'offline', 'workspace_id': SHOWCASE,
            'catalog_release_id': installation.showcase_catalog_id(),
            'default_actor_id': DEFAULT_ACTOR, 'personas': [persona.public() for persona in PERSONAS],
            'presets': PRESETS, 'default_board': DEFAULT_BOARD,
        })

    @router.post('/session')
    def session(body: DemoSessionInput, request: Request):
        require_origin(request)
        if body.actor_id not in ACTORS:
            raise StateError('access_denied')
        issued = installation.sessions.exchange_demo(installation.demo_policy, ACTORS, body.actor_id,
                                                      request.cookies.get(COOKIE_NAME))
        return set_session(issued, identity_mode='synthetic_demo')

    return router
