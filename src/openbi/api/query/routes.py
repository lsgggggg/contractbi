"""Fixed public read routes, delegated to storage's current ACL barrier."""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from openbi.api.state.session_routes import SafeRoute, error_responses, failure
from openbi.domain.contracts import ID, ErrorResponse, FactSet, QueryEvidence, ResultEnvelope
from openbi.domain.errors import http_status
from openbi.storage.reads import AuthorizedReads


def create_router(database, authorizer, access_dependency):
    router = APIRouter(prefix='/api/v1/workspaces/{workspace_id}', route_class=SafeRoute)
    reads = AuthorizedReads(database, authorizer)

    def endpoint(kind):
        def read(workspace_id: ID, id: ID, context=Depends(access_dependency)):
            with database.lock:
                if workspace_id != context.workspace_id:
                    return failure('access_denied', 404)
                answer = reads.read(kind, id, context)
                if answer.kind != 'ok':
                    status = http_status(answer.error.code, object_lookup=True)
                    return JSONResponse(status_code=status, content=ErrorResponse(
                        error=answer.error, request_id=None).model_dump(mode='json'))
                return JSONResponse(answer.value.model_dump(mode='json'),
                                    headers={'Cache-Control': 'no-store'})
        return read

    operations = (
        ('results', 'result_envelope', 'result_read', ResultEnvelope,
         'Current fingerprint mismatch refuses or requires new query; no creator-result fallback'),
        ('facts', 'fact_set', 'facts_read', FactSet,
         'Facts refer to authorized actual complete cells'),
        ('query-evidence', 'query_evidence', 'query_evidence_read', QueryEvidence,
         'redacted=true/sql_template=null for ordinary responses; parameters never returned'),
    )
    for path, kind, operation_id, response_type, privacy in operations:
        router.add_api_route('/' + path + '/{id}', endpoint(kind), methods=['GET'],
            operation_id=operation_id, response_model=response_type, status_code=200,
            responses=error_responses(403, 404, 409, 422, 503), openapi_extra={
                'x-openbi-owner': 'execution', 'x-openbi-privacy': privacy,
                'x-openbi-auth': {'mode': 'session_current_acl_fingerprint', 'action': 'read',
                                 'cookie': True, 'csrf': False, 'host_origin': False}})
    return router
