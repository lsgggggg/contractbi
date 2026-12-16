"""storage document routes construct response bytes inside the authorization barrier."""
from fastapi import APIRouter, Request, Query
from starlette.responses import JSONResponse
from openbi.domain.contracts import DashboardReadView, CursorPage, ID, ShortText
from openbi.domain.errors import http_status
from .session_routes import SafeRoute, COOKIE_NAME, failure, error_responses

def create_router(sessions,authorizer,versions,bindings):
    router=APIRouter(prefix='/api/v1/workspaces/{workspace_id}',route_class=SafeRoute)
    def context(request,workspace_id):
        sid=sessions.authenticate(request.cookies.get(COOKIE_NAME,''))
        result=authorizer.resolve_access(sid,workspace_id,'read')
        return result
    def respond(result):
        if result.kind=='error':return failure(result.error.code,http_status(result.error.code,object_lookup=True))
        response=JSONResponse(result.value.model_dump(mode='json'))
        response.headers['Cache-Control']='no-store'
        return response
    @router.get('/dashboards/{id}',response_model=DashboardReadView,operation_id='dashboard_read',
                status_code=200,responses=error_responses(403,404,409,422,503),
                openapi_extra={'x-openbi-auth':{'mode':'session_document_acl_and_binding','action':'read',
                    'cookie':True,'csrf':False,'host_origin':False}})
    def current(workspace_id: ID,id: ID,request: Request):
        with bindings.db.lock:
            ctx=context(request,workspace_id)
            if ctx.kind=='error': return respond(ctx)
            return respond(bindings.read_view(id,ctx.value))
    @router.get('/dashboards/{id}/versions',response_model=CursorPage,operation_id='dashboard_versions',
                status_code=200,responses=error_responses(403,404,422,503),
                openapi_extra={'x-openbi-auth':{'mode':'session_document_acl','action':'read',
                    'cookie':True,'csrf':False,'host_origin':False}})
    def listing(workspace_id: ID,id: ID,request: Request,
                limit: int=Query(None,ge=1,le=100),cursor: ShortText=Query(None,max_length=256)):
        with bindings.db.lock:
            ctx=context(request,workspace_id)
            if ctx.kind=='error': return respond(ctx)
            return respond(versions.list_versions(id,ctx.value,limit=20 if limit is None else limit,cursor=cursor))
    @router.get('/dashboards/{id}/versions/{vid}',response_model=DashboardReadView,operation_id='dashboard_version_read',
                status_code=200,responses=error_responses(403,404,409,422,503),
                openapi_extra={'x-openbi-auth':{'mode':'session_document_version_acl_and_binding','action':'read',
                    'cookie':True,'csrf':False,'host_origin':False}})
    def historical(workspace_id: ID,id: ID,vid: ID,request: Request):
        with bindings.db.lock:
            ctx=context(request,workspace_id)
            if ctx.kind=='error': return respond(ctx)
            return respond(bindings.read_view(id,ctx.value,vid))
    for route in router.routes:
        route.openapi_extra['x-openbi-owner']='storage'
    router.routes[0].openapi_extra['x-openbi-privacy']='Current actor/version binding under consistent authorization snapshot'
    router.routes[1].openapi_extra['x-openbi-privacy']='Typed immutable version summaries with pagination only'
    router.routes[2].openapi_extra['x-openbi-privacy']='Historical version read-only; no current-version or other-actor binding fallback'
    return router
