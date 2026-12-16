"""Frozen openbi-canon-v1 byte encoding and explicit content projections.

Canonical JSON is not json.dumps: JSON's short control escapes are forbidden by
this ABI. Parsing and serialization both reject floats and unsafe integers.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
import re
import struct
from typing import TypeAlias, cast
import unicodedata

JSONValue: TypeAlias = None | bool | int | str | list['JSONValue'] | dict[str, 'JSONValue']
JSONObject: TypeAlias = dict[str, JSONValue]
SAFE_INTEGER = 9_007_199_254_740_991
CANONICAL_VERSION = 'openbi-canon-v1'

OBJECT_KINDS = frozenset({
    'connection_spec', 'source_snapshot', 'contract_record', 'catalog_release',
    'access_context', 'policy_release', 'request_submission', 'request_proposal',
    'edit_proposal', 'clarification_set', 'governed_plan', 'query_ir',
    'execution_bundle', 'query_evidence', 'result_envelope', 'fact_set',
    'dashboard_document', 'document_version', 'job_snapshot', 'task_event',
    'resource_record', 'catalog_draft', 'confirmation_record', 'evidence_record',
    'connection_record', 'query_recipe', 'execution_record', 'model_attempt',
    'run_binding', 'artifact_acl', 'content_artifact',
})
ROOT_KINDS = frozenset({
    'connection_spec', 'source_snapshot', 'contract_record', 'catalog_release',
    'access_context', 'policy_release', 'request_submission', 'request_proposal',
    'edit_proposal', 'clarification_set', 'governed_plan', 'query_ir',
    'execution_bundle', 'query_evidence', 'result_envelope', 'fact_set',
    'dashboard_document', 'document_version', 'job_snapshot', 'task_event',
})
OBJECT_TAGS = {kind: 'openbi-' + kind.replace('_', '-') + '-v1' for kind in OBJECT_KINDS}


def _string(value: str) -> str:
    encoded: list[str] = ['"']
    for char in value:
        cp = ord(char)
        if 0xD800 <= cp <= 0xDFFF:
            raise ValueError('invalid_contract: surrogate code point')
        if char == '"':
            encoded.append('\\"')
        elif char == '\\':
            encoded.append('\\\\')
        elif cp < 0x20:
            encoded.append('\\u%04x' % cp)
        else:
            encoded.append(char)
    encoded.append('"')
    return ''.join(encoded)


def _encode(value: JSONValue, active: set[int]) -> str:
    if value is None:
        return 'null'
    if type(value) is bool:
        return 'true' if value else 'false'
    if type(value) is int:
        if abs(value) > SAFE_INTEGER:
            raise ValueError('invalid_contract: unsafe integer')
        return str(value)
    if type(value) is str:
        return _string(value)
    if type(value) not in (list, dict):
        raise ValueError('invalid_contract: only strict JSON values are allowed')
    identity = id(value)
    if identity in active:
        raise ValueError('invalid_contract: cyclic JSON value')
    active.add(identity)
    try:
        if type(value) is list:
            return '[' + ','.join(_encode(item, active) for item in cast(list[JSONValue], value)) + ']'
        mapping = cast(JSONObject, value)
        if any(type(key) is not str or not key.isascii() for key in mapping):
            raise ValueError('invalid_contract: object keys must be ASCII strings')
        return '{' + ','.join(_string(key) + ':' + _encode(mapping[key], active)
                              for key in sorted(mapping)) + '}'
    finally:
        active.remove(identity)


def canonical_json(value: JSONValue) -> bytes:
    """Encode values without implicit Unicode normalization or array sorting."""
    return _encode(value, set()).encode('utf-8')


def _pairs(items: list[tuple[str, JSONValue]]) -> JSONObject:
    result: JSONObject = {}
    for key, value in items:
        if key in result:
            raise ValueError('invalid_contract: duplicate JSON key')
        result[key] = value
    return result


def _reject_number(value: str) -> None:
    raise ValueError('invalid_contract: JSON float/non-finite number')


def parse_json(document: str | bytes) -> JSONValue:
    """Parse untrusted JSON before a dict can silently discard duplicate keys."""
    if isinstance(document, bytes):
        document = document.decode('utf-8', errors='strict')
    if document.startswith('\ufeff'):
        raise ValueError('invalid_contract: UTF-8 BOM')
    value = cast(JSONValue, json.loads(document, object_pairs_hook=_pairs,
                                     parse_float=_reject_number, parse_constant=_reject_number))
    canonical_json(value)
    return value


def frame(part: bytes) -> bytes:
    if type(part) is not bytes:
        raise ValueError('invalid_contract: frame requires bytes')
    if len(part) >= 1 << 64:
        raise ValueError('invalid_contract: frame length exceeds uint64')
    return struct.pack('>Q', len(part)) + part


def digest(tag: str, parts: Sequence[bytes]) -> str:
    if type(tag) is not str or not tag or any(0xD800 <= ord(c) <= 0xDFFF for c in tag):
        raise ValueError('invalid_contract: invalid digest tag')
    if tag in OBJECT_TAGS.values() and tag != 'openbi-source-snapshot-v1' and len(parts) != 1:
        raise ValueError('invalid_contract: object digest must have one canonical JSON part')
    if tag == 'openbi-semantic-signature-v1' and len(parts) != 1:
        raise ValueError('invalid_contract: semantic signature requires one projection')
    if tag == 'openbi-source-v1' and (not parts or len(parts) % 2):
        raise ValueError('invalid_contract: source digest requires schema/rows pairs')
    if tag == 'openbi-pack-content-v1' and (not parts or len(parts) % 2 != 1):
        raise ValueError('invalid_contract: pack digest requires manifest and path/content pairs')
    hasher = hashlib.sha256()
    hasher.update(frame(tag.encode('utf-8')))
    for part in parts:
        hasher.update(frame(part))
    return 'sha256:' + hasher.hexdigest()


def bytes_hash(content: bytes) -> str:
    """Raw artifact digest: deliberately no tag, text decoding or reordering."""
    if type(content) is not bytes:
        raise ValueError('invalid_contract: artifact requires raw bytes')
    return 'sha256:' + hashlib.sha256(content).hexdigest()


def normalize_kind(kind: str) -> str:
    split_acronyms = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', kind)
    normalized = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', split_acronyms).lower()
    if normalized not in OBJECT_TAGS:
        raise ValueError('invalid_contract: unknown content kind')
    return normalized


def content_hash(kind: str, mapping: Mapping[str, JSONValue]) -> str:
    """Hash an object/auxiliary public record, retaining every nested hash."""
    normalized = normalize_kind(kind)
    if normalized == 'source_snapshot':
        raise ValueError('invalid_contract: source snapshot requires approved logical rows')
    projected = {key: value for key, value in mapping.items() if key != 'content_hash'}
    if normalized == 'policy_release':
        # These three arrays are schema-declared sets. The order of grants,
        # predicates, bindings and rows remains untouched.
        for collection in ('grants', 'denies'):
            if collection not in projected:
                continue
            entries = projected[collection]
            if not isinstance(entries, list):
                raise ValueError('invalid_contract: policy entries must be array')
            copied: list[JSONValue] = []
            for raw in entries:
                entry = dict(_object(raw))
                for field in ('actions', 'metric_ids', 'column_ids'):
                    values = entry.get(field)
                    if not isinstance(values, list) or any(type(v) is not str or not v.isascii() for v in values):
                        raise ValueError('invalid_contract: policy set requires ASCII strings')
                    if len(set(cast(list[str], values))) != len(values):
                        raise ValueError('invalid_contract: duplicate policy set member')
                    entry[field] = sorted(cast(list[str], values))
                copied.append(entry)
            projected[collection] = copied
    return digest(OBJECT_TAGS[normalized], [canonical_json(projected)])


def validated_files(files: Sequence[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """Validate portable POSIX names, including directory-prefix collisions."""
    names: set[str] = set()
    portable: dict[str, str] = {}
    result: list[tuple[str, bytes]] = []
    for path, data in files:
        if type(path) is not str or type(data) is not bytes:
            raise ValueError('invalid_contract: files require path/bytes pairs')
        _string(path)
        segments = path.split('/')
        if (not path or path.startswith('/') or '\\' in path or '\x00' in path
                or any(s in ('', '.', '..') for s in segments)
                or any(':' in s for s in segments)):
            raise ValueError('invalid_contract: non-portable relative file path')
        if path in names:
            raise ValueError('invalid_contract: duplicate file path')
        names.add(path)
        # Register directory prefixes too: A/x and a/y conflict cross-platform.
        for length in range(1, len(segments) + 1):
            prefix = '/'.join(segments[:length])
            normalized = unicodedata.normalize('NFC', prefix).casefold()
            previous = portable.get(normalized)
            if previous is not None and previous != prefix:
                raise ValueError('invalid_contract: case/Unicode path conflict')
            portable[normalized] = prefix
        result.append((path, data))
    if any('/'.join(path.split('/')[:i]) in names for path in names
           for i in range(1, len(path.split('/')))):
        raise ValueError('invalid_contract: file/directory path conflict')
    return sorted(result, key=lambda item: item[0].encode('utf-8'))


def files_digest(tag: str, files: Sequence[tuple[str, bytes]],
                 prefix_parts: Sequence[bytes] = ()) -> str:
    parts = list(prefix_parts)
    for path, data in validated_files(files):
        parts.extend([path.encode('utf-8'), data])
    return digest(tag, parts)


def pack_content_hash(manifest: Mapping[str, JSONValue], files: Sequence[tuple[str, bytes]]) -> str:
    projected = {key: value for key, value in manifest.items()
                 if key not in ('content_hash', 'generated_at')}
    items = validated_files(files)
    declarations = manifest.get('files')
    if not isinstance(declarations, list):
        raise ValueError('invalid_contract: manifest files required')
    declared: dict[str, str] = {}
    for value in declarations:
        entry = _object(value)
        path = _text(entry.get('relative_path'))
        if path in declared or path in ('pack.yaml', 'manifest.json', 'pack-manifest.json'):
            raise ValueError('invalid_contract: manifest file cycle/duplicate')
        declared[path] = _text(entry.get('sha256'))
        if re.fullmatch(r'[0-9a-f]{64}', declared[path]) is None:
            raise ValueError('invalid_contract: manifest file sha256 must be lowercase hex')
    if set(declared) != {path for path, _ in items}:
        raise ValueError('invalid_contract: manifest file membership mismatch')
    for path, data in items:
        if declared[path] != hashlib.sha256(data).hexdigest():
            raise ValueError('invalid_contract: manifest file hash mismatch')
    return files_digest('openbi-pack-content-v1', items, [canonical_json(projected)])


def _object(value: JSONValue | Mapping[str, JSONValue]) -> Mapping[str, JSONValue]:
    if not isinstance(value, Mapping):
        raise ValueError('invalid_contract: expected object')
    return value


def _text(value: JSONValue) -> str:
    if type(value) is not str:
        raise ValueError('invalid_contract: expected string')
    return cast(str, value)


def _source_parts(schema: Mapping[str, JSONValue], rows: Sequence[JSONObject]) -> tuple[JSONObject, list[JSONObject]]:
    """Hash one approved logical table. Callers provide the approved scope only.

    schema is {table_id,columns:[{column_id,logical_type,nullable}],primary_key,
    uniqueness:"verified_full"}. No physical names, paths or timestamps enter.
    Rows map column IDs to strict JSON scalars; primary keys must be non-null,
    unique and comparable. Typed key order, not row insertion order, determines
    the source digest. DECIMAL cells stay strings throughout.
    """
    if set(schema) != {'table_id', 'columns', 'primary_key', 'uniqueness'}:
        raise ValueError('invalid_contract: source schema must be approved logical projection')
    if schema['uniqueness'] != 'verified_full':
        raise ValueError('invalid_contract: source primary key is not confirmed')
    _text(schema['table_id'])
    columns = schema['columns']
    keys = schema['primary_key']
    if not isinstance(columns, list) or not isinstance(keys, list) or not keys:
        raise ValueError('invalid_contract: columns and primary keys required')
    column_map: dict[str, Mapping[str, JSONValue]] = {}
    for raw in columns:
        col = _object(raw)
        if set(col) != {'column_id', 'logical_type', 'nullable'} or type(col['nullable']) is not bool:
            raise ValueError('invalid_contract: invalid logical column')
        name = _text(col['column_id'])
        if name in column_map:
            raise ValueError('invalid_contract: duplicate logical column')
        column_map[name] = col
    key_names = [_text(key) for key in keys]
    if len(set(key_names)) != len(key_names) or not set(key_names) <= set(column_map):
        raise ValueError('invalid_contract: invalid primary key columns')
    ordered: list[JSONObject] = []
    seen: set[bytes] = set()
    key_types: tuple[type, ...] | None = None
    for row in rows:
        if set(row) != set(column_map):
            raise ValueError('invalid_contract: source row scope mismatch')
        canonical_json(row)
        for name, col in column_map.items():
            value = row[name]
            if value is None:
                if not col['nullable']:
                    raise ValueError('invalid_contract: NULL in nonnullable column')
            elif col['logical_type'] == 'integer' and type(value) is not int:
                raise ValueError('invalid_contract: integer source type mismatch')
            elif col['logical_type'] == 'boolean' and type(value) is not bool:
                raise ValueError('invalid_contract: boolean source type mismatch')
            elif col['logical_type'] in ('string', 'decimal', 'date', 'datetime') and type(value) is not str:
                raise ValueError('invalid_contract: text source type mismatch')
            elif col['logical_type'] not in ('integer', 'boolean', 'string', 'decimal', 'date', 'datetime'):
                raise ValueError('invalid_contract: unknown logical type')
            if value is not None and col['logical_type'] == 'decimal' and re.fullmatch(
                    r'-?(0|[1-9][0-9]*)(\.[0-9]+)?', cast(str, value)) is None:
                raise ValueError('invalid_contract: invalid DecimalText source cell')
            if value is not None and col['logical_type'] == 'date':
                if re.fullmatch(r'\d{4}-\d{2}-\d{2}', cast(str, value)) is None:
                    raise ValueError('invalid_contract: invalid Date source cell')
                date.fromisoformat(cast(str, value))
            if value is not None and col['logical_type'] == 'datetime':
                if re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z', cast(str, value)) is None:
                    raise ValueError('invalid_contract: invalid Instant source cell')
                datetime.fromisoformat(cast(str, value).replace('Z', '+00:00'))
        key_values = [row[name] for name in key_names]
        if any(value is None or type(value) not in (int, str, bool) for value in key_values):
            raise ValueError('invalid_contract: invalid primary key value')
        types = tuple(type(value) for value in key_values)
        if key_types is not None and types != key_types:
            raise ValueError('invalid_contract: inconsistent primary key types')
        key_types = types
        key_bytes = canonical_json(key_values)
        if key_bytes in seen:
            raise ValueError('invalid_contract: duplicate source primary key')
        seen.add(key_bytes)
        ordered.append(row)
    def key_order(row: JSONObject) -> tuple[Decimal | int | str | bool, ...]:
        return tuple(Decimal(cast(str, row[name])) if column_map[name]['logical_type'] == 'decimal'
                     else cast(int | str | bool, row[name]) for name in key_names)
    ordered.sort(key=key_order)
    projected: JSONObject = dict(schema)
    projected['columns'] = [dict(column_map[name]) for name in sorted(column_map)]
    return projected, ordered


def source_content_hash(schema: Mapping[str, JSONValue], rows: Sequence[JSONObject]) -> str:
    """Single approved logical table: canonical schema + typed-PK-sorted rows."""
    projected, ordered = _source_parts(schema, rows)
    return digest('openbi-source-v1', [canonical_json(projected), canonical_json(ordered)])


def source_tables_content_hash(tables: Sequence[tuple[JSONObject, Sequence[JSONObject]]]) -> str:
    """Multiple approved tables sorted by logical table ID; no physical metadata.

    Each table contributes canonical schema and ordered rows as two framed parts.
    One table is byte-identical to source_content_hash, avoiding two source ABIs.
    """
    indexed: dict[str, tuple[JSONObject, list[JSONObject]]] = {}
    for schema, rows in tables:
        projection, ordered = _source_parts(schema, rows)
        identifier = _text(projection['table_id'])
        if identifier in indexed:
            raise ValueError('invalid_contract: duplicate approved source table')
        indexed[identifier] = projection, ordered
    if not indexed:
        raise ValueError('invalid_contract: empty approved source scope')
    parts: list[bytes] = []
    for identifier in sorted(indexed, key=lambda item: item.encode('utf-8')):
        projection, ordered = indexed[identifier]
        parts.extend([canonical_json(projection), canonical_json(ordered)])
    return digest('openbi-source-v1', parts)


def semantic_projection(contracts: Sequence[JSONObject], dimensions: Sequence[JSONObject],
                        authorized_coverage: Mapping[str, JSONValue],
                        field_types: Mapping[str, str]) -> JSONObject:
    """Project semantic values by logical metric/dimension IDs, never record IDs.

    field_types resolves FieldRef as ``table_id.column_id`` to logical type.
    Coverage is an explicitly authorized independent definition, never rows
    inferred from a query. Labels, physical mappings, IDs of artifacts, dates of
    registration and evidence IDs are omitted; timezone/calendar rules remain.
    """
    metrics: JSONObject = {}
    dims: JSONObject = {}
    for record in contracts:
        metric = _text(record.get('metric_id'))
        if metric in metrics:
            raise ValueError('invalid_contract: duplicate semantic metric')
        expression = _object(record.get('expression'))
        if expression.get('kind') == 'rows':
            expression_value: JSONObject = {'kind': 'rows', 'logical_type': 'integer'}
        elif expression.get('kind') == 'field':
            field = _object(expression.get('field'))
            key = _text(field.get('table_id')) + '.' + _text(field.get('column_id'))
            if key not in field_types:
                raise ValueError('invalid_contract: unresolved expression logical type')
            expression_value = {'kind': 'field', 'logical_type': field_types[key]}
        else:
            raise ValueError('invalid_contract: unknown semantic expression')
        values: JSONObject = {}
        for key in ('family', 'unit', 'grain', 'dimension_ops', 'time', 'null_policy', 'empty_policy'):
            if key not in record:
                raise ValueError('invalid_contract: incomplete semantic contract')
            values[key] = record[key]
        values['expression'] = expression_value
        metrics[metric] = values
    for dimension in dimensions:
        identifier = _text(dimension.get('dimension_id'))
        if identifier in dims:
            raise ValueError('invalid_contract: duplicate semantic dimension')
        field = _object(dimension.get('field'))
        key = _text(field.get('table_id')) + '.' + _text(field.get('column_id'))
        if key not in field_types or 'entity_domain' not in dimension:
            raise ValueError('invalid_contract: unresolved semantic dimension')
        dims[identifier] = {'logical_type': field_types[key], 'entity_domain': dimension['entity_domain']}
    if not set(authorized_coverage) <= set(dims):
        raise ValueError('invalid_contract: coverage dimension not declared')
    return {'metrics': metrics, 'dimensions': dims, 'authorized_coverage': dict(authorized_coverage)}


def semantic_signature(contracts: Sequence[JSONObject], dimensions: Sequence[JSONObject],
                       authorized_coverage: Mapping[str, JSONValue],
                       field_types: Mapping[str, str]) -> str:
    return digest('openbi-semantic-signature-v1', [canonical_json(
        semantic_projection(contracts, dimensions, authorized_coverage, field_types))])
