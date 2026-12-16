"""Catalog semantics from frozen contracts; no model, query or business branch."""
from openbi.domain.contracts import (
    AccessContext, CatalogDraft, ConfirmationRecord, ContractRecord,
    PolicyRelease, SourceSnapshot, EvidenceRecord,
)
from openbi.domain.hashing import bytes_hash, content_hash, parse_json
from openbi.domain.semantics import validate_domain
from openbi.connections.errors import require
from openbi.connections.ports import IngestionRepository
from .metrics import catalog_configuration


def draft_hash(draft: CatalogDraft) -> str:
    return content_hash('catalog_draft', draft.model_dump(mode='json'))


def validate_catalog(draft: CatalogDraft, snapshot: SourceSnapshot,
                     contracts: list[ContractRecord], repository: IngestionRepository,
                     context: AccessContext) -> None:
    require(draft.state != 'published', 'published draft immutable')
    require(draft_hash(draft) == draft.content_hash, 'draft digest')
    require(snapshot.object_id == draft.source_snapshot_id and snapshot.workspace_id == context.workspace_id,
            'source binding', 'stale_source')
    require(len(draft.contract_ids) == len(set(draft.contract_ids)) > 0 and
            set(draft.contract_ids) == {c.object_id for c in contracts}, 'contract reference closure')
    columns = {(t.table_id, c.column_id): c for t in snapshot.tables for c in t.columns}
    tables = {t.table_id: t for t in snapshot.tables}
    dims = {d.dimension_id: d for d in draft.dimensions}
    require(len(dims) == len(draft.dimensions), 'unique dimensions')
    for dimension in draft.dimensions:
        require((dimension.field.table_id, dimension.field.column_id) in columns, 'dimension field scope')
        require(dimension.entity_domain is None or len(dimension.entity_domain) == len(set(dimension.entity_domain)), 'coverage duplicate')
    require(len({c.metric_id for c in contracts}) == len(contracts), 'unique metrics')
    policy = repository.policy(context)
    require(policy.workspace_id == context.workspace_id and policy.version == context.policy_version,
            'current policy', 'stale_authorization')
    validate_domain('PolicyRelease', policy.model_dump(mode='json'))
    for contract in contracts:
        require(contract.workspace_id == context.workspace_id and contract.source_snapshot_id == snapshot.object_id,
                'contract source binding', 'stale_source')
        require(contract.confirmation != 'revoked', 'revoked contract')
        require(set(contract.grain) <= set(dims) and contract.time.dimension_id in contract.grain, 'contract grain')
        # Use the contract semantic validator once R002 is corrected; never copy its
        # family validation into a competing onboarding contract definition.
        validate_domain('ContractRecord', contract.model_dump(mode='json'))
        table_id = contract.expression.table_id if contract.expression.kind == 'rows' else contract.expression.field.table_id
        require(table_id in tables, 'metric table')
        require(all(dims[d].field.table_id == table_id for d in contract.grain), 'no joins in phase one')
        require(columns[(dims[contract.time.dimension_id].field.table_id,
                         dims[contract.time.dimension_id].field.column_id)].logical_type == 'date', 'calendar type')
        dependencies = set(tables[table_id].primary_key)
        dependencies.update(dims[d].field.column_id for d in contract.grain)
        if contract.expression.kind == 'field':
            field = contract.expression.field
            require((field.table_id, field.column_id) in columns, 'metric field scope')
            require(columns[(field.table_id, field.column_id)].logical_type in ('decimal', 'integer'), 'metric numeric type')
            dependencies.add(field.column_id)
        grants = [g for g in policy.grants if g.actor_id == context.actor_id and 'query' in g.actions
                  and contract.metric_id in g.metric_ids and dependencies <= set(g.column_ids)]
        denied = [g for g in policy.denies if g.actor_id == context.actor_id and 'query' in g.actions
                  and (contract.metric_id in g.metric_ids or bool(dependencies & set(g.column_ids)))]
        require(bool(grants) and not denied, 'current policy covers full dependencies', 'access_denied')
        for ref in contract.evidence:
            evidence = repository.evidence(context.workspace_id, ref.evidence_id)
            require(evidence.content_hash == ref.content_hash and evidence.kind == ref.kind and
                    evidence.scope == ref.scope and evidence.observed_at == ref.observed_at, 'evidence reference')
            raw = repository.content(context.workspace_id, evidence.content_artifact_id)
            require(bytes_hash(raw) == ref.content_hash, 'evidence byte hash')
            if ref.kind == 'full_scan':
                data = parse_json(raw)
                require(isinstance(data, dict), 'full scan evidence content')
                require(data.get('source_hash') == snapshot.content_hash, 'evidence source digest', 'stale_source')
                # Evidence includes manifest units and actual unit-column values.
                # Numeric columns are never interpreted as metadata labels.
                if contract.expression.kind == 'field':
                    declared = [v[2] for v in data.get('declared_units', [])
                        if v[:2] == [contract.expression.field.table_id, contract.expression.field.column_id]]
                    require(declared == [contract.unit], 'contract unit matches declared source')
                for dimension in draft.dimensions:
                    if dimension.entity_domain is not None:
                        declared_domains = data.get('declared_domains', {})
                        require(declared_domains.get(dimension.dimension_id) == dimension.entity_domain, 'independent coverage definition')
                for unit in data.get('observed_unit_values', []):
                    require(unit == contract.unit or contract.family == 'row_count', 'mixed units')
    catalog_configuration(draft, contracts, repository, context.workspace_id)


def validate_approval(draft: CatalogDraft, approval: ConfirmationRecord,
                      contracts: list[ContractRecord], context: AccessContext) -> None:
    record = approval.approval
    require(record.draft_id == draft.draft_id and record.draft_hash == draft.content_hash, 'approval binds hash')
    require(approval.approved_by == context.actor_id, 'approval actor', 'access_denied')
    require(len(record.contract_ids) == len(set(record.contract_ids)) and
            set(record.contract_ids) == set(draft.contract_ids), 'all contracts confirmed')
    needed = {r.evidence_id for c in contracts for r in c.evidence}
    require(len(record.evidence_ids) == len(set(record.evidence_ids)) and set(record.evidence_ids) == needed,
            'all evidence confirmed')
