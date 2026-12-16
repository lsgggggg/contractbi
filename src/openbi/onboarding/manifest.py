"""Manifest boundary uses the contract adapter only. No local fallback schema."""
from openbi.domain.contracts import SamplePackManifest
from openbi.domain.contracts.registry import TYPES
from openbi.domain.hashing import parse_json, canonical_json
from openbi.connections.errors import IngestionError, require
from pydantic import ValidationError


def parse_manifest(content: bytes) -> SamplePackManifest:
    require(len(content) <= 5 * 1024 * 1024, 'manifest byte limit', 'import_rejected')
    adapter = TYPES['SamplePackManifest']
    try:
        value = parse_json(content)
        require(isinstance(value, dict), 'manifest object')
        require(value.get('schema_version') == 'openbi/sample_pack/v1', 'manifest version', 'unsupported_schema_version')
        return adapter.validate_json(canonical_json(value))
    except (ValidationError, UnicodeError, ValueError) as error:
        if isinstance(error, IngestionError): raise
        raise IngestionError('invalid_contract', 'manifest contract validation') from error
