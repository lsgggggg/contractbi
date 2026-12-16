"""application HTTP operations use trusted sessions, CSRF and the current authorization lock."""
from fastapi import APIRouter, Request, Header
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter
from starlette.responses import JSONResponse, StreamingResponse
from openbi.domain.contracts import (ID, RequestSubmission, JobSnapshot, ClarificationAnswer, ClarificationSet,
                                     CancelInput, RefreshRequest, EditProposal, ErrorResponse, TaskEvent, NonNegativeInt)
from openbi.api.state.session_routes import COOKIE_NAME, check_origin, failure
from openbi.domain.errors import http_status
from openbi.application.service import successful
from openbi.observability.events import event_stream, cursor
from openbi.storage.errors import StateError


# Frozen contract R7 transport metadata for the eight application-owned operations.
OPERATION_METADATA = {'request_create': {'x-openbi-owner': 'application',
                    'x-openbi-auth': {'mode': 'session_current_acl',
                                      'action': 'query',
                                      'cookie': True,
                                      'csrf': True,
                                      'host_origin': True},
                    'x-openbi-privacy': 'Client workspace/actor fields do not grant identity; live '
                                        'failure never switches to offline',
                    'x-openbi-idempotency': {'header': 'Idempotency-Key',
                                             'required': True,
                                             'scope': ['workspace',
                                                       'actor',
                                                       'operation',
                                                       'target',
                                                       'key'],
                                             'same_body': 'reuse_job',
                                             'different_body': '409'}},
 'job_read': {'x-openbi-owner': 'application',
              'x-openbi-auth': {'mode': 'session_job_acl',
                                'action': 'read',
                                'cookie': True,
                                'csrf': False,
                                'host_origin': False},
              'x-openbi-privacy': 'Current authorized job owner/readers; no raw exception or secret '
                                  'content',
              'x-openbi-idempotency': None},
 'job_events': {'x-openbi-owner': 'application',
                'x-openbi-auth': {'mode': 'session_job_acl_each_batch',
                                  'action': 'read',
                                  'cookie': True,
                                  'csrf': False,
                                  'host_origin': False},
                'x-openbi-privacy': 'Committed monotone events only; reconnect never re-executes, '
                                    'revocation closes stream',
                'x-openbi-idempotency': None},
 'job_clarify': {'x-openbi-owner': 'application',
                 'x-openbi-auth': {'mode': 'session_job_owner_current_acl',
                                   'action': 'query',
                                   'cookie': True,
                                   'csrf': True,
                                   'host_origin': True},
                 'x-openbi-privacy': 'Only issued question/option IDs; consumed clarification is not '
                                     're-executed',
                 'x-openbi-idempotency': {'header': 'Idempotency-Key',
                                          'required': True,
                                          'scope': ['workspace', 'actor', 'operation', 'target', 'key'],
                                          'same_body': 'reuse_job',
                                          'different_body': '409'}},
 'job_clarification_read': {'x-openbi-owner': 'application',
                            'x-openbi-auth': {'mode': 'session_job_owner_current_acl',
                                              'action': 'query',
                                              'cookie': True,
                                              'csrf': False,
                                              'host_origin': False},
                            'x-openbi-privacy': 'Issued clarification bound to this job and workspace '
                                                'only; missing, mismatched or cross-workspace lookup is '
                                                '404. Recheck the job owner and current authorization; '
                                                'stable refusal codes on permission change. Answered or '
                                                'expired sets remain readable; only job_clarify decides '
                                                'whether an answer is still allowed.',
                            'x-openbi-idempotency': None},
 'job_cancel': {'x-openbi-owner': 'application',
                'x-openbi-auth': {'mode': 'session_job_owner',
                                  'action': 'read',
                                  'cookie': True,
                                  'csrf': True,
                                  'host_origin': True},
                'x-openbi-privacy': 'Cancel/terminal commit race handled atomically; cannot cancel '
                                    "another actor's job",
                'x-openbi-idempotency': {'header': 'Idempotency-Key',
                                         'required': True,
                                         'scope': ['workspace', 'actor', 'operation', 'target', 'key'],
                                         'same_body': 'reuse_job',
                                         'different_body': '409'}},
 'dashboard_edit': {'x-openbi-owner': 'application',
                    'x-openbi-auth': {'mode': 'session_document_head_current_acl',
                                      'action': 'edit',
                                      'cookie': True,
                                      'csrf': True,
                                      'host_origin': True},
                    'x-openbi-privacy': 'New immutable presentation version, zero new execution for '
                                        'valid restyle/table edit',
                    'x-openbi-idempotency': {'header': 'Idempotency-Key',
                                             'required': True,
                                             'scope': ['workspace',
                                                       'actor',
                                                       'operation',
                                                       'target',
                                                       'key'],
                                             'same_body': 'reuse_job',
                                             'different_body': '409'}},
 'dashboard_refresh': {'x-openbi-owner': 'application',
                       'x-openbi-auth': {'mode': 'session_document_head_current_acl',
                                         'action': 'query',
                                         'cookie': True,
                                         'csrf': True,
                                         'host_origin': True},
                       'x-openbi-privacy': 'Explicit snapshot/catalog target, current policy, revision '
                                           'CAS and atomic complete binding publication',
                       'x-openbi-idempotency': {'header': 'Idempotency-Key',
                                                'required': True,
                                                'scope': ['workspace',
                                                          'actor',
                                                          'operation',
                                                          'target',
                                                          'key'],
                                                'same_body': 'reuse_job',
                                                'different_body': '409'}}}

class RequestRoute(APIRoute):
    def get_route_handler(self):
        original=super().get_route_handler()
        async def handler(request):
            try:return await original(request)
            except RequestValidationError:return failure('invalid_contract',422)
            except StateError as error:
                return failure(error.code,http_status(error.code,object_lookup='id' in request.path_params))
        return handler


def create_router(service, sessions, *, allowed_origins: tuple[str, ...]):
    router = APIRouter(prefix='/api/v1/workspaces/{workspace_id}', route_class=RequestRoute)
    errors={status:{'model':ErrorResponse} for status in (403,404,409,422,503)}
    read_errors={status:value for status,value in errors.items() if status!=409}

    def context(request, workspace_id, action, *, mutation=False):
        if mutation:
            check_origin(request, allowed_origins)
            csrf = request.headers.get('x-csrf-token')
            if csrf is None:
                raise StateError('access_denied')
        else:
            csrf = None
        session_id = sessions.authenticate(request.cookies.get(COOKIE_NAME, ''), csrf=csrf)
        return successful(service.auth.resolve_access(session_id, workspace_id, action))

    def respond(snapshot):
        response = JSONResponse(snapshot.model_dump(mode='json'), status_code=202)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @router.post('/requests', response_model=JobSnapshot, status_code=202, operation_id='request_create',responses=errors)
    def submit(workspace_id: ID, body: RequestSubmission, request: Request,
               key: str = Header(alias='Idempotency-Key')):
        with service.db.lock:
            ctx = context(request, workspace_id, 'query', mutation=True)
            result = service.submit(ctx, body, key)
            return respond(service.get(ctx, result.object_id))

    @router.get('/jobs/{id}', response_model=JobSnapshot, operation_id='job_read',responses=read_errors)
    def get(workspace_id: ID, id: ID, request: Request):
        with service.db.lock:
            ctx = context(request, workspace_id, 'read')
            response = JSONResponse(service.get(ctx, id).model_dump(mode='json'))
            response.headers['Cache-Control'] = 'no-store'
            return response

    @router.get('/jobs/{id}/events', response_class=StreamingResponse, response_model=TaskEvent, operation_id='job_events',
                responses={**read_errors,200:{'content':{'text/event-stream':{'schema':{'$ref':'#/components/schemas/TaskEvent'}}}}})
    async def events(workspace_id: ID, id: ID, request: Request,
                     last_event_id: str = Header(default=None, alias='Last-Event-ID',
                         json_schema_extra=TypeAdapter(NonNegativeInt).json_schema())):
        after = cursor(last_event_id)
        with service.db.lock:
            ctx = context(request, workspace_id, 'read')
            service.get(ctx, id)
        return StreamingResponse(event_stream(service, ctx, id, after, disconnected=request.is_disconnected),
            media_type='text/event-stream', headers={'Cache-Control':'no-store', 'X-Accel-Buffering':'no'})

    @router.get('/jobs/{id}/clarifications/{clarification_id}', response_model=ClarificationSet,
                status_code=200, operation_id='job_clarification_read', responses=errors,
                openapi_extra={'x-openbi-auth':{'mode':'session_job_owner_current_acl','action':'query',
                    'cookie':True,'csrf':False,'host_origin':False}, 'x-openbi-owner':'application',
                    'x-openbi-privacy':'Issued clarification bound to this job and workspace only; missing, mismatched or cross-workspace lookup is 404. Recheck the job owner and current authorization; stable refusal codes on permission change. Answered or expired sets remain readable; only job_clarify decides whether an answer is still allowed.'})
    def clarification(workspace_id: ID, id: ID, clarification_id: ID, request: Request):
        with service.db.lock:
            ctx = context(request, workspace_id, 'query')
            response = JSONResponse(service.clarification(ctx, id, clarification_id).model_dump(mode='json'))
            response.headers['Cache-Control'] = 'no-store'
            return response

    @router.post('/jobs/{id}/clarifications', response_model=JobSnapshot, status_code=202, operation_id='job_clarify',responses=errors)
    def clarify(workspace_id: ID, id: ID, body: ClarificationAnswer, request: Request,
                key: str = Header(alias='Idempotency-Key')):
        with service.db.lock:
            ctx = context(request, workspace_id, 'query', mutation=True)
            return respond(service.answer(ctx, id, body, key))

    @router.post('/jobs/{id}/cancel', response_model=JobSnapshot, status_code=202, operation_id='job_cancel',responses=errors)
    def cancel(workspace_id: ID, id: ID, body: CancelInput, request: Request,
               key: str = Header(alias='Idempotency-Key')):
        with service.db.lock:
            ctx = context(request, workspace_id, 'read', mutation=True)
            return respond(service.cancel(ctx, id, key))

    @router.post('/dashboards/{id}/refresh', response_model=JobSnapshot, status_code=202, operation_id='dashboard_refresh',responses=errors)
    def refresh(workspace_id: ID, id: ID, body: RefreshRequest, request: Request,
                key: str = Header(alias='Idempotency-Key')):
        with service.db.lock:
            ctx = context(request, workspace_id, 'query', mutation=True)
            return respond(service.refresh(ctx, id, body, key))

    @router.post('/dashboards/{id}/edits', response_model=JobSnapshot, status_code=202, operation_id='dashboard_edit',responses=errors)
    def edit(workspace_id: ID, id: ID, body: EditProposal, request: Request,
             key: str = Header(alias='Idempotency-Key')):
        with service.db.lock:
            ctx = context(request, workspace_id, 'edit', mutation=True)
            return respond(service.edit(ctx, id, body, key))

    for route in router.routes:
        route.openapi_extra = OPERATION_METADATA[route.operation_id]
    return router
