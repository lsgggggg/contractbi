"""Explicit storage session routes; safe validation failures contain no request values."""
from fastapi import APIRouter, Request
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from starlette.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from openbi.domain.contracts import LocalSessionInput, SyntheticSessionInput, SessionView, ErrorResponse
from openbi.domain.errors import http_status
from openbi.storage.errors import StateError, info

COOKIE_NAME='openbi_session'

class SafeRoute(APIRoute):
    def get_route_handler(self):
        original=super().get_route_handler()
        async def handler(request):
            try: return await original(request)
            except RequestValidationError:
                return failure('invalid_contract',422)
            except StateError as error:
                return failure(error.code,http_status(error.code,object_lookup=error.object_lookup))
            except (OSError, SQLAlchemyError):
                return failure('storage_unavailable',503)
        return handler

def error_responses(*statuses):
    return {status: {'model': ErrorResponse} for status in statuses}

def failure(code,status):
    return JSONResponse(ErrorResponse(error=info(code),request_id=None).model_dump(mode='json'),status_code=status)

def check_origin(request: Request,allowed_origins,*,browser_same_origin_get=False):
    base=str(request.base_url).rstrip('/')
    if base not in allowed_origins or request.headers.get('host') != request.url.netloc:
        raise StateError('access_denied')
    origin=request.headers.get('origin')
    if (origin is None and browser_same_origin_get and request.method == 'GET'
            and request.headers.getlist('sec-fetch-site') == ['same-origin']
            and len(request.headers.getlist('referer')) == 1):
        # Browsers omit Origin on same-origin GET. Require their same-origin
        # Fetch Metadata and an exact-origin referrer in that case only.
        from urllib.parse import urlsplit
        try:
            referer = urlsplit(request.headers.get('referer', ''))
        except ValueError:
            raise StateError('access_denied') from None
        origin = f'{referer.scheme}://{referer.netloc}'
    if origin not in allowed_origins or origin!=base: raise StateError('access_denied')
    if request.query_params: raise StateError('invalid_contract')

def set_session(issued, *, identity_mode=None):
    payload = issued.view.model_dump(mode='json')
    if identity_mode is not None:
        payload['identity_mode'] = identity_mode
    response=JSONResponse(payload)
    response.set_cookie(COOKIE_NAME,issued.credentials.cookie_token,httponly=True,samesite='strict',
                        secure=False,path='/',max_age=43200)
    response.headers['Cache-Control']='no-store'
    return response

def create_router(sessions,*,allowed_origins=('http://127.0.0.1:18080',)):
    router=APIRouter(route_class=SafeRoute)
    @router.post('/session/local',response_model=SessionView,operation_id='session_local',
                 status_code=200,responses=error_responses(403,422,503),
                 openapi_extra={'x-openbi-auth':{'mode':'one_time_local_bootstrap','action':None,
                    'cookie':False,'csrf':False,'host_origin':True}})
    def local(body: LocalSessionInput,request: Request):
        with sessions.db.lock:
            check_origin(request,allowed_origins)
            return set_session(sessions.exchange_bootstrap(body.bootstrap_token))
    @router.post('/session/synthetic',response_model=SessionView,operation_id='session_synthetic',
                 status_code=200,responses=error_responses(403,404,422,503),
                 openapi_extra={'x-openbi-auth':{'mode':'existing_local_owner_demo_only','action':'admin',
                    'cookie':True,'csrf':True,'host_origin':True}})
    def synthetic(body: SyntheticSessionInput,request: Request):
        with sessions.db.lock:
            check_origin(request,allowed_origins)
            csrf=request.headers.get('x-csrf-token')
            if csrf is None: raise StateError('access_denied')
            sid=sessions.authenticate(request.cookies.get(COOKIE_NAME,''),csrf=csrf)
            return set_session(sessions.switch_synthetic(sid,body))
    for route in router.routes:
        route.openapi_extra['x-openbi-owner']='storage'
    router.routes[0].openapi_extra['x-openbi-privacy']='Bootstrap token never in logs or URL; HttpOnly/SameSite cookie and response-body CSRF'
    router.routes[1].openapi_extra['x-openbi-privacy']='Existing local owner session required; workspace must be synthetic demo'
    return router
