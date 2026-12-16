"""Short-lived bounded DuckDB import/scan process; not an OS sandbox."""
from __future__ import annotations
from dataclasses import replace
import multiprocessing
import math
from pathlib import Path
from time import monotonic
from openbi.domain.contracts import ConnectionSpec, PhysicalTable, ImportLimits
from .csv_import import TableData, validate_table, cell
from .errors import IngestionError, require
from .data_worker import DEFAULT_DATA_TIMEOUT_SECONDS, worker as _worker
from .spawn import start_data_process

def quote(identifier: str) -> str:
    require(bool(identifier) and len(identifier) <= 128 and '\x00' not in identifier,
            'invalid physical identifier', 'import_rejected')
    return '"' + identifier.replace('"', '""') + '"'


def _payload(tables):
    return tuple((t.table.physical_schema, t.table.physical_name,
        tuple((c.column_id, c.physical_name, c.logical_type, c.nullable) for c in t.table.columns),
        t.rows) for t in tables)


def _validated_reply(mode, value, tables, limits):
    """Rebuild only from retained parent contracts; distrust the worker reply."""
    try:
        require(type(value) is tuple and len(value) == len(tables), 'reply tables', 'import_rejected')
        require(all(type(rows) is tuple for rows in value) and
                sum(len(rows) for rows in value) <= limits.rows, 'reply size', 'import_rejected')
        result = []
        for item, rows in zip(tables, value):
            columns = {c.column_id: c for c in item.table.columns}
            checked = []
            for row in rows:
                require(type(row) is dict and set(row) == set(columns), 'reply columns', 'import_rejected')
                copied = {}
                for column_id, column in columns.items():
                    field = row[column_id]
                    require(field is None or type(field) in (int, bool, str), 'physical type mismatch', 'import_rejected')
                    if mode == 'scan' and field is not None and column.logical_type in ('string', 'decimal', 'date', 'datetime'):
                        require(type(field) is str, 'physical text mapping', 'import_rejected')
                        field = cell(field, column.logical_type, column.nullable)
                    copied[column_id] = field
                checked.append(copied)
            if mode == 'write':
                require(tuple(checked) == item.rows, 'write reply changed', 'import_rejected')
            result.append(validate_table(replace(item, rows=tuple(checked))))
        return tuple(result)
    except (ValueError, TypeError, KeyError) as error:
        # These same validation failures previously produced the worker's
        # generic rejection. No partially validated TableData escapes.
        raise IngestionError('import_rejected', 'controlled import failed') from error


def controlled_database(mode: str, path: Path, tables: tuple[TableData, ...],
                        limits: ImportLimits, timeout_seconds: float = DEFAULT_DATA_TIMEOUT_SECONDS) -> tuple[TableData, ...]:
    require(type(timeout_seconds) in (int, float) and math.isfinite(timeout_seconds)
            and 0 < timeout_seconds <= DEFAULT_DATA_TIMEOUT_SECONDS, 'bounded data deadline')
    require(mode in ('write', 'scan'), 'database operation')
    require(path.is_absolute() and '..' not in path.parts, 'database canonical path', 'unsafe_data_dir')
    for parent in (path, *path.parents):
        require(not parent.is_symlink(), 'database path links', 'unsafe_data_dir')
    require(path.parent.is_dir(), 'database parent exists', 'unsafe_data_dir')
    require(mode != 'write' or not path.exists(), 'immutable data candidate', 'import_rejected')
    require(bool(tables) and sum(len(t.rows) for t in tables) <= limits.rows, 'import size', 'import_rejected')
    require(all(len(t.table.columns) <= limits.columns for t in tables), 'import columns', 'import_rejected')
    limits = ImportLimits.model_validate_json(limits.model_dump_json())
    tables = tuple(replace(t, table=PhysicalTable.model_validate_json(t.table.model_dump_json())) for t in tables)
    if mode == 'write': tables = tuple(validate_table(t) for t in tables)
    payload = _payload(tables)
    ctx = multiprocessing.get_context('spawn')
    receiving, sending = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_worker, args=(sending, mode, str(path), payload, (limits.rows, limits.columns)))
    deadline = monotonic() + timeout_seconds
    try:
        start_data_process(process)
        sending.close()
        remaining = deadline - monotonic()
        if remaining <= 0 or not receiving.poll(remaining):
            raise IngestionError('import_rejected', 'controlled import timeout')
        try:
            status, value = receiving.recv()
        except EOFError as error:
            raise IngestionError('import_rejected', 'controlled import interrupted') from error
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise IngestionError('import_rejected', 'controlled import timeout')
        # Join observes the native process exit, within the same budget used for
        # startup and receipt. A valid message alone does not prove clean exit.
        process.join(remaining)
        if process.is_alive() or monotonic() >= deadline:
            raise IngestionError('import_rejected', 'controlled import timeout')
        require(not process.is_alive() and process.exitcode == 0 and status == 'ok',
                'controlled import failed', 'import_rejected')
        result = _validated_reply(mode, value, tables, limits)
        if monotonic() >= deadline:
            raise IngestionError('import_rejected', 'controlled import timeout')
        return result
    finally:
        receiving.close()
        sending.close()
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
                process.join(2)
            if process.is_alive():
                process.kill()
                process.join(2)
            require(not process.is_alive(), 'controlled import could not stop', 'import_rejected')
            process.join(0)
        process.close()


def scan_database(path: Path, table_mappings: tuple[PhysicalTable, ...],
                  connection: ConnectionSpec, limits: ImportLimits,
                  timeout_seconds: float = DEFAULT_DATA_TIMEOUT_SECONDS) -> tuple[TableData, ...]:
    require(connection.kind == 'duckdb' and 'secret_ref' not in connection.model_dump(), 'DuckDB connection', 'import_rejected')
    scope = {s.table_id: set(s.column_ids) for s in connection.scope}
    require(len(scope) == len(connection.scope), 'duplicate scope', 'access_denied')
    items = []
    for table in table_mappings:
        require(table.table_id in scope and scope[table.table_id] <= {c.column_id for c in table.columns}, 'source scope', 'access_denied')
        require(set(table.primary_key) <= scope[table.table_id], 'source key scope', 'access_denied')
        scoped = table.model_copy(update={'columns': [c for c in table.columns if c.column_id in scope[table.table_id]]})
        items.append(TableData(scoped, ()))
    require(set(scope) == {i.table.table_id for i in items}, 'scope tables complete', 'access_denied')
    return controlled_database('scan', path, tuple(items), limits, timeout_seconds)
