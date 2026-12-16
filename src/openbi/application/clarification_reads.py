"""Read issued clarification history without replacing immutable artifacts."""
from openbi.domain.contracts import AccessContext, ClarificationSet
from openbi.domain.semantics import validate_domain
from openbi.storage import Artifacts, Jobs
from openbi.storage.errors import StateError
from .idempotency import consumed_id


def read_clarification(service, context: AccessContext, job_id: str,
                       clarification_id: str | None = None) -> ClarificationSet:
    with service.db.transaction(write=False) as connection:
        job = service._job(connection, context, job_id, action='query')
        identifier = clarification_id if clarification_id is not None else job.clarification_id
        if identifier is None:
            raise StateError('not_ready')
        events = Jobs(service.db, connection).events(context.workspace_id, job_id)
        if not any(event.kind == 'clarification' and event.artifact_ref == identifier for event in events):
            raise StateError('access_denied')
        artifacts = Artifacts(service.db, connection)
        value = artifacts.get(context.workspace_id, 'clarification_set', identifier, ClarificationSet)
        if value.request_id != job.request_id:
            raise StateError('access_denied')
        if value.auth_version != context.auth_version:
            raise StateError('stale_authorization')
        receipt_id = consumed_id(identifier)
        if artifacts.row(context.workspace_id, 'clarification_set', receipt_id) is None:
            return value
        receipt = artifacts.get(context.workspace_id, 'clarification_set', receipt_id, ClarificationSet)
        if (receipt.request_id != value.request_id or receipt.provenance.parents != [identifier]
                or receipt.questions != value.questions or receipt.auth_version != value.auth_version
                or receipt.catalog_release_id != value.catalog_release_id):
            raise StateError('invalid_bindings')
        answered = {answer.question_id: answer for answer in value.answered}
        for answer in receipt.answered:
            if answer.question_id in answered and answered[answer.question_id] != answer:
                raise StateError('invalid_bindings')
            answered[answer.question_id] = answer
        raw = value.model_dump(mode='json')
        raw['answered'] = [answer.model_dump(mode='json') for answer in answered.values()]
        validate_domain('ClarificationSet', raw)
        return ClarificationSet.model_validate(raw)
