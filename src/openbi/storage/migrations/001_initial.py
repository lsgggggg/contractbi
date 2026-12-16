"""Idempotent, transactional initial migration; user_version is not a table."""
from openbi.storage.models import metadata, SCHEMA_VERSION

def upgrade(connection):
    version = connection.exec_driver_sql('PRAGMA user_version').scalar_one()
    if version not in (0, SCHEMA_VERSION):
        raise ValueError('unsupported_schema_version')
    if version == 0:
        existing=list(connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").scalars())
        if existing:raise ValueError('init_failed')
        metadata.create_all(connection)
        connection.exec_driver_sql('PRAGMA user_version=1')
    actual = set(connection.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").scalars())
    if actual != set(metadata.tables):
        raise ValueError('init_failed')
    for name, table in metadata.tables.items():
        rows=list(connection.exec_driver_sql('PRAGMA table_info(' + name + ')'))
        columns = {row[1] for row in rows}
        if columns != set(table.columns.keys()):
            raise ValueError('init_failed')
        for row in rows:
            declared=table.columns[row[1]]
            if row[2]!=str(declared.type) or bool(row[3])!=(not declared.nullable):raise ValueError('init_failed')
            if bool(row[5])!=declared.primary_key:raise ValueError('init_failed')
        foreign=list(connection.exec_driver_sql('PRAGMA foreign_key_list(' + name + ')'))
        if len(foreign)!=len(table.foreign_keys):raise ValueError('init_failed')
    if list(connection.exec_driver_sql('PRAGMA foreign_key_check')):raise ValueError('init_failed')
