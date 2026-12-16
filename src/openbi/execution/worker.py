"""Small spawn target: native bindings only, no catalog or contract imports."""
from datetime import date, datetime, timezone
from decimal import Decimal
import os
from time import monotonic

QUERY_STARTUP_BUDGET_MS = 60000


def connect(path, configuration):
    import duckdb
    return duckdb.connect(path, read_only=True, config=configuration)


def typed(value):
    if isinstance(value, Decimal):
        return format(value, 'f')
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError('naive timestamp')
        return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
    if isinstance(value, date):
        return value.isoformat()
    if value is not None and type(value) not in (str, int, bool):
        raise ValueError('unapproved scalar type')
    return value


def worker(pipe, path, sql, parameters, diagnostic_sql, diagnostic_parameters,
           probe_rows, configuration, driver_factory):
    os.environ.clear()
    connection = None
    try:
        connection = driver_factory(path, configuration)
        # Configure the spill root before disabling external access. Lock the
        # gate and verify it before any analysis or bound parameter is executed.
        connection.execute('SET enable_external_access = false')
        connection.execute('SET lock_configuration = true')
        controls = connection.execute("SELECT current_setting('enable_external_access'), "
            "current_setting('autoload_known_extensions'), current_setting('autoinstall_known_extensions')").fetchone()
        if controls != (False, False, False):
            pipe.send(('error', 'unsafe_sql'))
            return
        # Internal readiness handshake: execution starts at the child-reported
        # configuration readback, never at a delayed parent receive time.
        pipe.send(('ready', (controls, monotonic())))
        diagnostic = connection.execute(diagnostic_sql, diagnostic_parameters).fetchone()
        pipe.send(('diagnostic', diagnostic))
        cursor = connection.execute(sql, parameters)
        for _ in range(probe_rows):
            row = cursor.fetchone()
            if row is None:
                break
            pipe.send(('row', tuple(typed(value) for value in row)))
        pipe.send(('eof', None))
    except Exception:
        pipe.send(('error', 'source_unavailable'))
    finally:
        if connection is not None:
            connection.close()
        pipe.close()
