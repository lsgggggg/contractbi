"""Trusted scenarios and structured proposals share one scope check with live decoding."""
from collections.abc import Mapping
from openbi.domain.contracts import (RequestProposal, RequestSubmission, AuthorizedCatalog,
    AccessContext, StructuredSubmission, OfflineSubmission, LiveSubmission)
from openbi.domain.semantics import validate_domain
from openbi.storage.repositories import envelope, new_id
from openbi.storage.errors import StateError
from openbi.models.compatible_http import strict_json
from openbi.models.gateway import ModelGateway
from openbi.models.attempts import AttemptSink
from openbi.domain.protocols import CancellationToken


def scope_check(proposal: RequestProposal, catalog: AuthorizedCatalog, context: AccessContext) -> None:
    if proposal.workspace_id != context.workspace_id or catalog.workspace_id != context.workspace_id:
        raise StateError('access_denied')
    if not set(proposal.metric_ids) <= set(catalog.allowed_metric_ids):
        raise StateError('access_denied')
    dimensions = set(proposal.dimension_ids) | {p.dimension_id for p in proposal.filters}
    if proposal.time is not None:
        dimensions.add(proposal.time.field_dimension_id)
    if not dimensions <= set(catalog.allowed_dimension_ids):
        raise StateError('access_denied')


class ProposalService:
    def __init__(self, gateway: ModelGateway, scenarios: Mapping[str, RequestProposal] | None = None):
        self.gateway = gateway
        self.scenarios = {key: RequestProposal.model_validate(value.model_dump(mode='json'))
                          for key, value in (scenarios or {}).items()}

    def understand(self, submission: RequestSubmission, catalog: AuthorizedCatalog,
                   context: AccessContext, job_id: str, cancellation: CancellationToken,
                   sink: AttemptSink, *, live_enabled: bool = True) -> RequestProposal:
        if submission.workspace_id != context.workspace_id:
            raise StateError('access_denied')
        if isinstance(submission, StructuredSubmission):
            raw = submission.payload.proposal.model_dump(mode='json')
        elif isinstance(submission, OfflineSubmission):
            scenario = self.scenarios.get(submission.payload.scenario_id)
            if scenario is None:
                raise StateError('unsupported_query_shape')
            raw = scenario.model_dump(mode='json')
            raw['workspace_id'] = context.workspace_id
        elif isinstance(submission, LiveSubmission):
            if not live_enabled:
                raise StateError('model_unavailable')
            proposal = self.gateway.generate(submission.payload.text, submission.payload.provider_id,
                catalog, job_id, cancellation, sink,
                lambda content: self.decode(content, catalog, context))
            raw = proposal.model_dump(mode='json')
        else:
            raise StateError('invalid_contract')
        raw.update(object_id=new_id('prop'), provenance={'origin': 'derived', 'producer': 'openbi',
                   'parents': [submission.object_id]})
        proposal = RequestProposal.model_validate(raw)
        # Unsupported shapes/operators belong to the deterministic planner; do not truncate them.
        scope_check(proposal, catalog, context)
        return proposal

    @staticmethod
    def decode(content: str, catalog: AuthorizedCatalog, context: AccessContext) -> RequestProposal:
        try:
            raw = strict_json(content)
            allowed = {'intent', 'metric_ids', 'dimension_ids', 'filters', 'time', 'operator', 'display', 'title'}
            if not isinstance(raw, dict) or not set(raw) <= allowed:
                raise ValueError()
            # Only names in the current authorized projection can resolve to IDs.
            for field, entries, identifier in [('metric_ids', catalog.metrics, 'metric_id'),
                                               ('dimension_ids', catalog.dimensions, 'dimension_id')]:
                if isinstance(raw.get(field), list):
                    resolved = []
                    for value in raw[field]:
                        matches = [getattr(e, identifier) for e in entries if e.label == value]
                        resolved.append(matches[0] if len(matches) == 1 else value)
                    raw[field] = resolved
            proposal = RequestProposal.model_validate({**envelope('request_proposal', new_id('prop'),
                context.workspace_id), **raw})
            scope_check(proposal, catalog, context)
            return proposal
        except (ValueError, TypeError, StateError):
            raise StateError('invalid_model_output') from None
