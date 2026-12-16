"""One approved fact query, immutable recipes, and explicit fresh-plan rebuilds."""
from datetime import date, datetime, timedelta, timezone
from openbi.domain.contracts import (Ok, Err, Clarified, ClarificationSet, TimeQuestion,
    TimeOption, PlanningOutput, GovernedPlan, QueryIR, QueryRecipe, OrderBy)
from openbi.storage.repositories import envelope, new_id
from openbi.storage.errors import StateError, info
from .validate import (QueryRepository, require, validate_proposal, coverage_domain, signature)


class Planner:
    def __init__(self, repository: QueryRepository, request_id: str, query_settings):
        self.repository = repository
        self.request_id = request_id
        self.settings = query_settings
        # Only plans minted by this trusted service are accepted by its compiler.
        self._approved = {}

    def approved(self, ir):
        entry = self._approved.get(ir.object_id)
        require(entry is not None and entry[0] == ir, 'unsafe_sql')
        return entry[1:]

    def plan(self, proposal, catalog, context, pins):
        try:
            metadata = self.repository.metadata(context, catalog, pins)
            if proposal.time is None:
                require(len(proposal.metric_ids) == 1 and proposal.metric_ids[0] in catalog.allowed_metric_ids,
                        'access_denied')
                contract = metadata.contract(proposal.metric_ids[0])
                today = date.today().isoformat()
                question = TimeQuestion(question_id=new_id('question'), slot='time', message_key='select_time',
                    options=[TimeOption(option_id=new_id('option'), label='today', value={
                        'field_dimension_id': contract.time.dimension_id, 'start': today, 'end': today,
                        'timezone': contract.time.timezone})])
                return Clarified(kind='clarification', value=ClarificationSet(
                    **envelope('clarification_set', new_id('clarify'), context.workspace_id),
                    request_id=self.request_id, catalog_release_id=catalog.object_id,
                    auth_version=context.auth_version,
                    expires_at=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat().replace('+00:00', 'Z'),
                    questions=[question], answered=[]))
            contract = validate_proposal(proposal, catalog, metadata)
            scope = self.repository.scope(context, proposal, metadata)
            plan_id, query_id = new_id('plan'), new_id('query')
            plan = GovernedPlan(**envelope('governed_plan', plan_id, context.workspace_id),
                request_id=self.request_id, proposal_id=proposal.object_id, pins=pins,
                query_ids=[query_id], dependencies=[], contract_ids=[contract.object_id],
                access_context_id=context.object_id, permit_id=None, guarantee_status='none')
            ir = QueryIR(**envelope('query_ir', query_id, context.workspace_id), plan_id=plan_id,
                source_snapshot_id=pins.source_snapshot_id, metric_id=contract.metric_id,
                operator=proposal.operator, dimension_ids=proposal.dimension_ids, filters=proposal.filters,
                time=proposal.time, order_by=[OrderBy(field_id=d, direction='asc') for d in proposal.dimension_ids],
                limit=min(1000, self.settings.max_rows), policy_context_id=context.object_id,
                coverage=coverage_domain(contract, metadata, scope, proposal))
            recipe = QueryRecipe(recipe_id=new_id('recipe'), document_query_id=query_id, proposal=proposal,
                initial_plan_id=plan_id, initial_pins=pins, contract_ids=[contract.object_id],
                semantic_signature=signature(metadata, contract, scope, proposal))
            self._approved[query_id] = (ir, plan, proposal, catalog, context)
            return Ok(kind='ok', value=PlanningOutput(plan=plan, queries=[ir], recipes=[recipe]))
        except StateError as error:
            return Err(kind='error', error=info(error.code))
        except (ValueError, StopIteration):
            return Err(kind='error', error=info('invalid_contract'))

    def limit(self, ir, limit: int):
        """Trusted orchestration only; the public proposal has no limit override."""
        entry = self._approved[ir.object_id]
        require(entry[0] == ir and limit <= self.settings.max_rows)
        changed = QueryIR.model_validate({**ir.model_dump(mode='json'), 'limit': limit})
        self._approved[ir.object_id] = (changed, *entry[1:])
        return changed

    def rebuild(self, recipe, catalog, context, pins):
        try:
            metadata = self.repository.metadata(context, catalog, pins)
            contract = validate_proposal(recipe.proposal, catalog, metadata)
            scope = self.repository.scope(context, recipe.proposal, metadata)
            require(signature(metadata, contract, scope, recipe.proposal) == recipe.semantic_signature, 'stale_catalog')
            return self.plan(recipe.proposal, catalog, context, pins)
        except StateError as error:
            return Err(kind='error', error=info(error.code))
