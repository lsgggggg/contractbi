"""Issued option IDs are the only inputs that can modify a pending proposal."""
from datetime import datetime, timedelta, timezone
from openbi.domain.contracts import (ClarificationSet, ClarificationAnswer, RequestProposal,
    AuthorizedCatalog, AccessContext, TimeQuestion, MetricQuestion, DisplayQuestion)
from openbi.domain.semantics import validate_domain
from openbi.storage.repositories import new_id, now, envelope
from openbi.storage.errors import StateError


def expires() -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def stale(clarification: ClarificationSet, catalog: AuthorizedCatalog, context: AccessContext) -> bool:
    return (clarification.catalog_release_id != catalog.object_id or clarification.auth_version != context.auth_version
        or datetime.fromisoformat(clarification.expires_at.replace('Z', '+00:00')) <= datetime.now(timezone.utc))


def issued(value: ClarificationSet, request_id: str, proposal: RequestProposal,
           catalog: AuthorizedCatalog, context: AccessContext) -> ClarificationSet:
    raw = value.model_dump(mode='json')
    raw.update(**envelope('clarification_set', new_id('clar'), context.workspace_id),
        request_id=request_id, catalog_release_id=catalog.object_id,
        auth_version=context.auth_version, expires_at=expires(), answered=[])
    raw['provenance']['parents'] = [proposal.object_id]
    result = ClarificationSet.model_validate(raw)
    validate_domain('ClarificationSet', result.model_dump(mode='json'))
    for question in result.questions:
        for option in question.options:
            if isinstance(question, MetricQuestion) and option.value not in catalog.allowed_metric_ids:
                raise StateError('access_denied')
            if isinstance(question, TimeQuestion) and option.value.field_dimension_id not in catalog.allowed_dimension_ids:
                raise StateError('access_denied')
    if not result.questions or any(not q.options for q in result.questions):
        raise StateError('invalid_bindings')
    return result


def apply_answer(clarification: ClarificationSet, answer: ClarificationAnswer,
                 proposal: RequestProposal, catalog: AuthorizedCatalog,
                 context: AccessContext) -> RequestProposal:
    if answer.clarification_id != clarification.object_id or stale(clarification, catalog, context):
        raise StateError('clarification_required')
    if not answer.answers or len({a.question_id for a in answer.answers}) != len(answer.answers):
        raise StateError('invalid_contract')
    answered = {a.question_id for a in clarification.answered}
    questions = {q.question_id: q for q in clarification.questions}
    raw = proposal.model_dump(mode='json')
    for choice in answer.answers:
        question = questions.get(choice.question_id)
        if question is None or choice.question_id in answered:
            raise StateError('invalid_contract')
        option = next((o for o in question.options if o.option_id == choice.option_id), None)
        if option is None:
            raise StateError('invalid_contract')
        if isinstance(question, TimeQuestion):
            raw['time'] = option.value.model_dump(mode='json')
        elif isinstance(question, MetricQuestion):
            if option.value not in catalog.allowed_metric_ids:
                raise StateError('access_denied')
            raw['metric_ids'] = [option.value]
        elif isinstance(question, DisplayQuestion):
            raw['display'] = option.value
    raw['object_id'] = new_id('prop')
    return RequestProposal.model_validate(raw)
