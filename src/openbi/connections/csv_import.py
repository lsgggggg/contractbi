"""Strict bounded CSV -> logical rows. No type inference or business names."""
from __future__ import annotations
import csv
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import io
import re
from openbi.domain.contracts import PhysicalTable, ConnectionSpec, ImportLimits
from openbi.domain.hashing import JSONValue, source_content_hash
from .errors import IngestionError, require


@dataclass(frozen=True)
class TableData:
    table: PhysicalTable
    rows: tuple[dict[str, JSONValue], ...]
    units: tuple[tuple[str, str | None], ...] = ()

    def schema(self) -> dict[str, JSONValue]:
        return {'table_id': self.table.table_id, 'columns': [
            {'column_id': c.column_id, 'logical_type': c.logical_type, 'nullable': c.nullable}
            for c in self.table.columns], 'primary_key': list(self.table.primary_key), 'uniqueness': 'verified_full'}


def cell(text: str, kind: str, nullable: bool) -> JSONValue:
    require(len(text) <= 2000, 'cell length', 'import_rejected')
    if text == '':
        require(nullable, 'missing nonnullable cell', 'import_rejected')
        return None
    if kind == 'string':
        require(len(text) <= 2000 and '\x00' not in text, 'string length/NUL', 'import_rejected')
        return text
    if kind == 'integer':
        require(bool(re.fullmatch(r'-?(0|[1-9][0-9]*)', text)), 'integer syntax', 'import_rejected')
        number = int(text)
        require(abs(number) <= 9007199254740991, 'safe integer', 'import_rejected')
        return number
    if kind == 'decimal':
        require(bool(re.fullmatch(r'-?(0|[1-9][0-9]*)(\.[0-9]+)?', text)), 'decimal syntax', 'import_rejected')
        try:
            number = Decimal(text)
            require(number.is_finite() and abs(number) < Decimal('10000000000')
                    and number == number.quantize(Decimal('0.01')), 'DECIMAL(12,2) loss', 'import_rejected')
            return format(number, '.2f')
        except InvalidOperation as error:
            raise IngestionError('import_rejected', 'invalid decimal') from error
    if kind == 'boolean':
        require(text in ('true', 'false'), 'boolean syntax', 'import_rejected')
        return text == 'true'
    if kind in ('date', 'datetime'):
        try:
            if kind == 'date':
                require(bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', text)), 'date syntax', 'import_rejected')
                date.fromisoformat(text)
            else:
                require(bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z', text)), 'UTC instant', 'import_rejected')
                text = datetime.fromisoformat(text.replace('Z', '+00:00')).isoformat(timespec='microseconds').replace('+00:00', 'Z')
            return text
        except ValueError as error:
            raise IngestionError('import_rejected', 'invalid calendar cell') from error
    raise IngestionError('import_rejected', 'unsupported logical type')


def validate_table(data: TableData) -> TableData:
    table = data.table
    require(bool(table.primary_key), 'confirmed primary key required', 'import_rejected')
    require(len({c.column_id for c in table.columns}) == len(table.columns), 'duplicate column ID', 'import_rejected')
    require(len({c.physical_name for c in table.columns}) == len(table.columns), 'duplicate physical column', 'import_rejected')
    try:
        source_content_hash(data.schema(), data.rows)
    except ValueError as error:
        raise IngestionError('import_rejected', 'type/null/primary key invariant') from error
    confirmed = PhysicalTable.model_validate_json(table.model_dump_json()).model_copy(
        update={'row_count': len(data.rows), 'uniqueness': 'verified_full'})
    return replace(data, table=confirmed)


def parse_csv(content: bytes, table: PhysicalTable, connection: ConnectionSpec,
              limits: ImportLimits, units: tuple[tuple[str, str | None], ...] = ()) -> TableData:
    require(len(content) <= limits.bytes, 'byte limit', 'import_rejected')
    require(connection.kind == 'csv_import', 'CSV connection kind', 'import_rejected')
    require('secret_ref' not in connection.model_dump(), 'connection secrets unsupported', 'import_rejected')
    entries = {s.table_id: s.column_ids for s in connection.scope}
    require(len(entries) == len(connection.scope) and table.table_id in entries, 'scope table', 'access_denied')
    allowed = set(entries[table.table_id])
    known = {c.column_id: c for c in table.columns}
    require(len(allowed) == len(entries[table.table_id]) and allowed <= set(known), 'scope columns', 'access_denied')
    require(set(table.primary_key) <= allowed, 'scope contains primary key', 'access_denied')
    try:
        text = content.decode('utf-8-sig', errors='strict')
        require('\x00' not in text, 'CSV NUL', 'import_rejected')
        reader = csv.reader(io.StringIO(text, newline=''), strict=True)
        header = next(reader)
        require(0 < len(header) <= limits.columns and all(header) and len(set(header)) == len(header),
                'CSV header invalid', 'import_rejected')
        require(len(known) == len(table.columns) and set(header) == {c.physical_name for c in table.columns},
                'CSV explicit column mapping', 'import_rejected')
        positions = {name: i for i, name in enumerate(header)}
        columns = [c for c in table.columns if c.column_id in allowed]
        rows = []
        for raw in reader:
            require(len(rows) < limits.rows and len(raw) == len(header), 'CSV rows/width limit', 'import_rejected')
            rows.append({c.column_id: cell(raw[positions[c.physical_name]], c.logical_type, c.nullable) for c in columns})
    except (UnicodeError, csv.Error, StopIteration) as error:
        raise IngestionError('import_rejected', 'malformed UTF-8 CSV') from error
    scoped = table.model_copy(update={'columns': columns})
    return validate_table(TableData(scoped, tuple(rows), tuple((k, v) for k, v in units if k in allowed)))
