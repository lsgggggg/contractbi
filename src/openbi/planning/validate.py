"""Trusted metadata and current storage authorization used by every query stage."""
from dataclasses import dataclass
from typing import Protocol
from openbi.domain.contracts import (AccessContext, AuthorizedCatalog, CatalogRelease,
    ConnectionSpec, ContractRecord, SourceSnapshot, ResourceRecord, RequestProposal,
    AuthorizedScope, QueryIR, VersionPins)
from openbi.domain.hashing import semantic_signature
from openbi.domain.semantics import validate_domain
from openbi.storage.repositories import Artifacts
from openbi.storage.errors import StateError


class SnapshotResources(Protocol):
    """Composition supplies the immutable onboarding import's registered data file."""
    def resolve(self, snapshot: SourceSnapshot, connection: ConnectionSpec) -> ResourceRecord: ...


@dataclass(frozen=True)
class Metadata:
    catalog: CatalogRelease
    snapshot: SourceSnapshot
    connection: ConnectionSpec
    contracts: tuple[ContractRecord, ...]

    def contract(self, metric_id: str) -> ContractRecord:
        return next(c for c in self.contracts if c.metric_id == metric_id)


def require(condition: bool, code: str = 'invalid_bindings') -> None:
    if not condition:
        raise StateError(code)


class QueryRepository:
    def __init__(self, database, authorizer):
        self.db, self.auth = database, authorizer

    def metadata(self, context: AccessContext, catalog: AuthorizedCatalog,
                 pins: VersionPins) -> Metadata:
        with self.db.transaction(write=False) as c:
            self.auth.current(c, context, 'query')
            a = Artifacts(self.db, c)
            full = a.get(context.workspace_id, 'catalog_release', catalog.object_id, CatalogRelease)
            projection = self.auth.authorized_catalog(context, full)
            require(projection.kind == 'ok' and projection.value == catalog, 'access_denied')
            require(pins.catalog_release_id == full.object_id and
                    pins.source_snapshot_id == full.source_snapshot_id, 'stale_catalog')
            require(pins.policy_version == context.policy_version, 'stale_authorization')
            require(full.status == 'published', 'stale_catalog')
            snapshot = a.get(context.workspace_id, 'source_snapshot', full.source_snapshot_id, SourceSnapshot)
            connection = a.get(context.workspace_id, 'connection_spec', snapshot.connection_id, ConnectionSpec)
            contracts = tuple(a.get(context.workspace_id, 'contract_record', cid, ContractRecord)
                              for cid in catalog.contract_ids)
            require(all(x.confirmation == 'confirmed' and x.source_snapshot_id == snapshot.object_id
                        for x in contracts), 'stale_catalog')
            return Metadata(full, snapshot, connection, contracts)

    def scope(self, context: AccessContext, proposal: RequestProposal,
              metadata: Metadata) -> AuthorizedScope:
        answer = self.auth.authorize_query(context, proposal, metadata.catalog)
        if answer.kind != 'ok':
            raise StateError(answer.error.code)
        return answer.value


def proposal_for(ir: QueryIR) -> RequestProposal:
    from openbi.storage.repositories import envelope, new_id
    return RequestProposal(**envelope('request_proposal', new_id('proposal'), ir.workspace_id),
        intent='query', metric_ids=[ir.metric_id], dimension_ids=ir.dimension_ids,
        filters=ir.filters, time=ir.time, operator=ir.operator, display='table')


def coverage_domain(contract: ContractRecord, metadata: Metadata, scope: AuthorizedScope,
                    proposal: RequestProposal):
    if contract.family != 'snapshot':
        return None
    entities = [d for d in metadata.catalog.dimensions if d.dimension_id in contract.grain
                and d.dimension_id != contract.time.dimension_id]
    require(len(entities) == 1, 'unsupported_query_shape')
    entity = entities[0]
    if entity.entity_domain is None:
        return None
    from openbi.domain.contracts import Coverage
    domain = set(entity.entity_domain)
    for predicate in [*scope.row_predicates, *proposal.filters]:
        if predicate.dimension_id == entity.dimension_id:
            values = [predicate.value] if predicate.op == 'eq' else predicate.values
            domain.intersection_update(v.value for v in values)
    return Coverage(dimension_id=entity.dimension_id, expected_domain=sorted(domain))


def signature(metadata: Metadata, contract: ContractRecord, scope: AuthorizedScope,
              proposal: RequestProposal) -> str:
    dimension_ids = set(contract.grain) | set(proposal.dimension_ids) | {p.dimension_id for p in proposal.filters}
    dimensions = [d.model_dump(mode='json') for d in metadata.catalog.dimensions
                  if d.dimension_id in dimension_ids]
    coverage = coverage_domain(contract, metadata, scope, proposal)
    return semantic_signature([contract.model_dump(mode='json')], dimensions,
        {} if coverage is None else {coverage.dimension_id: coverage.expected_domain},
        {t.table_id + '.' + col.column_id: col.logical_type
         for t in metadata.snapshot.tables for col in t.columns})


def validate_proposal(proposal: RequestProposal, catalog: AuthorizedCatalog,
                      metadata: Metadata) -> ContractRecord:
    require(proposal.workspace_id == catalog.workspace_id, 'access_denied')
    require(len(proposal.metric_ids) == 1, 'unsupported_query_shape')
    require(proposal.metric_ids[0] in catalog.allowed_metric_ids, 'access_denied')
    require(proposal.operator in {'sum', 'count', 'period_end'}, 'unsupported_operator')
    contract = metadata.contract(proposal.metric_ids[0])
    expected = {'flow': 'sum', 'row_count': 'count', 'snapshot': 'period_end'}[contract.family]
    require(proposal.operator == expected, 'illegal_aggregation')
    require(proposal.time is not None, 'clarification_required')
    validate_domain('RequestProposal', proposal.model_dump(mode='json'))
    require(proposal.time.field_dimension_id == contract.time.dimension_id and
            proposal.time.timezone == contract.time.timezone, 'invalid_bindings')
    fields = set(proposal.dimension_ids) | {p.dimension_id for p in proposal.filters} | {contract.time.dimension_id}
    require(fields <= set(catalog.allowed_dimension_ids), 'access_denied')
    require(len(set(proposal.dimension_ids)) == len(proposal.dimension_ids))
    require(set(proposal.dimension_ids) <= set(contract.grain), 'unsupported_query_shape')
    dimensions = {d.dimension_id: d for d in metadata.catalog.dimensions}
    field_types = {t.table_id + '.' + col.column_id: col.logical_type for t in metadata.snapshot.tables for col in t.columns}
    for predicate in proposal.filters:
        dimension = dimensions[predicate.dimension_id]
        logical = field_types[dimension.field.table_id + '.' + dimension.field.column_id]
        values = [predicate.value] if predicate.op == 'eq' else predicate.values
        require(all(v.type == logical for v in values), 'invalid_bindings')
    if contract.family == 'snapshot':
        require(contract.time.dimension_id not in proposal.dimension_ids, 'unsupported_query_shape')
    require(metadata.connection.read_only, 'access_denied')
    return contract
