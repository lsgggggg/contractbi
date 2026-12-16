"""Contract-free internal import payload and DuckDB worker (not an OS sandbox)."""
from datetime import date, datetime, timezone
from decimal import Decimal
import os

DEFAULT_DATA_TIMEOUT_SECONDS = 60.0
_TYPES = {'string': 'VARCHAR', 'integer': 'BIGINT', 'decimal': 'DECIMAL(12,2)',
          'date': 'DATE', 'datetime': 'TIMESTAMP', 'boolean': 'BOOLEAN'}


def quote(identifier):
    if not identifier or len(identifier) > 128 or '\x00' in identifier:
        raise ValueError('invalid physical identifier')
    return '"' + identifier.replace('"', '""') + '"'


def worker(pipe, mode, path, tables, limits):
    # Only primitive process payloads cross this boundary; no configuration,
    # credentials, contract models or repositories are imported/unpickled.
    os.environ.clear()
    try:
        import duckdb
        connection = duckdb.connect(path, read_only=mode == 'scan', config={
            'threads': '2', 'memory_limit': '256MiB', 'max_temp_directory_size': '256MiB',
            'enable_external_access': 'false', 'autoload_known_extensions': 'false',
            'autoinstall_known_extensions': 'false'})
        try:
            output, total = [], 0
            if mode == 'write':
                connection.execute('BEGIN')
            for schema, physical_name, columns, rows in tables:
                if len(columns) > limits[1]:
                    raise ValueError('import columns')
                name = quote(schema) + '.' + quote(physical_name)
                if mode == 'write':
                    total += len(rows)
                    if total > limits[0]:
                        raise ValueError('import size')
                    if schema != 'main':
                        connection.execute('CREATE SCHEMA IF NOT EXISTS ' + quote(schema))
                    definitions = ','.join(quote(physical) + ' ' + _TYPES[kind] +
                        ('' if nullable else ' NOT NULL') for _, physical, kind, nullable in columns)
                    connection.execute('CREATE TABLE ' + name + ' (' + definitions + ')')
                    if rows:
                        connection.executemany('INSERT INTO ' + name + ' VALUES (' +
                            ','.join('?' for _ in columns) + ')',
                            [[row[column_id] for column_id, *_ in columns] for row in rows])
                    output.append(rows)
                else:
                    cursor = connection.execute('SELECT ' + ','.join(quote(c[1]) for c in columns) + ' FROM ' + name)
                    raw = cursor.fetchmany(limits[0] + 1)
                    total += len(raw)
                    if total > limits[0]:
                        raise ValueError('source row limit')
                    scanned = []
                    for values in raw:
                        row = {}
                        for (column_id, _, kind, _), value in zip(columns, values):
                            if isinstance(value, Decimal):
                                if kind != 'decimal': raise ValueError('physical decimal mapping')
                                value = format(value, 'f')
                            elif isinstance(value, datetime):
                                if kind != 'datetime': raise ValueError('physical instant mapping')
                                value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
                                value = value.isoformat(timespec='microseconds').replace('+00:00', 'Z')
                            elif isinstance(value, date):
                                if kind != 'date': raise ValueError('physical calendar mapping')
                                value = value.isoformat()
                            if value is not None and type(value) not in (int, bool, str):
                                raise ValueError('physical type mismatch')
                            row[column_id] = value
                        scanned.append(row)
                    output.append(tuple(scanned))
            if mode == 'write':
                connection.execute('COMMIT')
            response = tuple(output)
        finally:
            connection.close()
        # One success reply, only after native close; parent also awaits exit0.
        pipe.send(('ok', response))
    except Exception:
        pipe.send(('error', 'import_rejected'))
    finally:
        pipe.close()
