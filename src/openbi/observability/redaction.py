"""Closed public projections; no exception text, prompts, endpoints or secrets."""
from openbi.domain.contracts import ErrorInfo, PublicAttempt, ModelAttempt, SafeContext
from openbi.domain.errors import validate_error_code


def safe_error(code: str, *, job_id: str | None = None, stage: str | None = None) -> ErrorInfo:
    code = validate_error_code(code)
    context = {}
    if job_id is not None:
        context['job_id'] = job_id
    if stage is not None:
        context['stage'] = stage
    return ErrorInfo(code=code, retryable=code in {'storage_unavailable', 'version_conflict',
        'run_binding_conflict', 'model_timeout', 'query_timeout'}, message_key=code,
        safe_context=SafeContext.model_validate(context))


def public_attempt(attempt: ModelAttempt) -> PublicAttempt:
    return PublicAttempt.model_validate({key: value for key, value in
        attempt.model_dump(mode='json').items() if key != 'request_hash'})
