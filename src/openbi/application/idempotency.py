"""Stable operation/target scopes; storage owns job claims and metadata transactions."""
import re
from openbi.domain.hashing import canonical_json, bytes_hash
from openbi.storage.errors import StateError


def validate_key(key: str) -> str:
    if type(key) is not str or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', key) is None:
        raise StateError('invalid_contract')
    return key


def body_hash(body) -> str:
    return bytes_hash(canonical_json(body.model_dump(mode='json')))


def receipt_id(workspace: str, actor: str, operation: str, target: str, key: str) -> str:
    digest = bytes_hash(canonical_json([workspace, actor, operation, target, validate_key(key)]))
    return 'idem_' + digest.removeprefix('sha256:')[:48]


def consumed_id(clarification_id: str) -> str:
    return 'consumed_' + bytes_hash(canonical_json(clarification_id)).removeprefix('sha256:')[:48]
