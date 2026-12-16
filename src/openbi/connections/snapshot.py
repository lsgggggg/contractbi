"""Logical source hashes do not include DuckDB file layout or capture time."""
from openbi.domain.contracts import ConnectionSpec, SourceSnapshot, Provenance
from openbi.domain.hashing import source_tables_content_hash
from openbi.domain.semantics import validate_domain
from .csv_import import TableData, validate_table
from .errors import require
from .resources import instant


def snapshot(connection: ConnectionSpec, tables: tuple[TableData, ...], snapshot_id: str,
             captured_at: str | None = None) -> SourceSnapshot:
    require(bool(tables), 'empty source', 'import_rejected')
    verified = tuple(validate_table(table) for table in tables)
    digest = source_tables_content_hash([(t.schema(), t.rows) for t in verified])
    result = SourceSnapshot(schema_version='openbi/source_snapshot/v1', object_id=snapshot_id,
        workspace_id=connection.workspace_id, provenance=Provenance(origin=connection.provenance.origin,
        producer='controlled_import', parents=[connection.object_id]), connection_id=connection.object_id,
        data_revision='data_' + digest[7:47], captured_at=captured_at or instant(), content_hash=digest,
        tables=[t.table for t in verified])
    validate_domain('ConnectionSpec', connection.model_dump(mode='json'), {'SourceSnapshot': result.model_dump(mode='json')})
    validate_domain('SourceSnapshot', result.model_dump(mode='json'))
    return result
