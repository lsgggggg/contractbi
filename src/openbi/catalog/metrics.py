"""Explicit contract catalog configuration, retained as immutable definition evidence."""
from pydantic import ValidationError
from openbi.domain.contracts import CatalogRelease, CatalogDraft, ContractRecord
from openbi.domain.contracts.registry import TYPES
from openbi.domain.hashing import bytes_hash, canonical_json
from openbi.domain.semantics import validate_domain, ContractViolation
from openbi.connections.errors import IngestionError, require
from openbi.connections.ports import IngestionRepository

CONFIGURATION_SCOPE = 'explicit catalog configuration'


def parse_configuration(raw: bytes) -> CatalogRelease:
    try:
        configuration = TYPES['CatalogRelease'].validate_json(raw)
        require(configuration.status == 'draft' and configuration.approved_by is None
                and configuration.published_at is None, 'unapproved configuration')
        validate_domain('CatalogRelease', configuration.model_dump(mode='json'))
        return configuration
    except (ValidationError, ContractViolation, ValueError) as error:
        raise IngestionError('invalid_contract', 'catalog configuration contract') from error


def validate_configuration(configuration: CatalogRelease, contracts: list[ContractRecord],
                           draft: CatalogDraft, workspace_id: str) -> None:
    # Revalidate copies too: model_copy is not a structural validation boundary.
    configuration = parse_configuration(canonical_json(configuration.model_dump(mode='json')))
    require(configuration.workspace_id == workspace_id
            and configuration.source_snapshot_id == draft.source_snapshot_id
            and configuration.dimensions == draft.dimensions, 'configuration source and dimensions')
    require(set(configuration.contract_ids) == set(draft.contract_ids)
            == {contract.object_id for contract in contracts}, 'configuration contract closure')
    require(all(c.workspace_id == workspace_id and c.source_snapshot_id == draft.source_snapshot_id
                for c in contracts), 'configuration contract source')
    validate_domain('CatalogRelease', configuration.model_dump(mode='json'),
                    {contract.object_id: contract.model_dump(mode='json') for contract in contracts})


def catalog_configuration(draft: CatalogDraft, contracts: list[ContractRecord],
                          repository: IngestionRepository, workspace_id: str) -> CatalogRelease:
    """Names come only from the exact definition evidence approved with contracts."""
    references = []
    for contract in contracts:
        matches = [ref for ref in contract.evidence
                   if ref.kind == 'definition' and ref.scope == CONFIGURATION_SCOPE]
        require(len(matches) == 1, 'one explicit metric configuration per contract')
        references.append(matches[0])
    require(bool(references) and all(ref == references[0] for ref in references),
            'contracts share immutable metric configuration')
    ref = references[0]
    evidence = repository.evidence(workspace_id, ref.evidence_id)
    require(evidence.kind == ref.kind and evidence.content_hash == ref.content_hash
            and evidence.scope == ref.scope and evidence.observed_at == ref.observed_at,
            'configuration evidence reference')
    raw = repository.content(workspace_id, evidence.content_artifact_id)
    require(bytes_hash(raw) == ref.content_hash, 'configuration byte hash')
    configuration = parse_configuration(raw)
    validate_configuration(configuration, contracts, draft, workspace_id)
    return configuration
