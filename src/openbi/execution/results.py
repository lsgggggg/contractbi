"""Materialize observed cells, without treating absent or NULL cells as zero."""
from openbi.domain.contracts import ColumnSpec, Completeness, CellQuality, ResultEnvelope
from openbi.domain.semantics import validate_domain
from openbi.storage.repositories import envelope, new_id, now
from openbi.planning.validate import require


def columns(program):
    ir, metadata = program.ir, program.metadata
    dims = {d.dimension_id: d for d in metadata.catalog.dimensions}
    physical = {t.table_id + '.' + c.column_id: c for t in metadata.snapshot.tables for c in t.columns}
    result = []
    for identifier in ir.dimension_ids:
        d = dims[identifier]
        col = physical[d.field.table_id + '.' + d.field.column_id]
        result.append(ColumnSpec(field_id=identifier, label=d.label,
                                logical_type=col.logical_type, nullable=col.nullable, unit=None))
    contract = metadata.contract(ir.metric_id)
    metric = next(m for m in metadata.catalog.metrics if m.metric_id == ir.metric_id)
    logical = 'integer' if contract.family == 'row_count' else physical[
        contract.expression.field.table_id + '.' + contract.expression.field.column_id].logical_type
    result.append(ColumnSpec(field_id='value', label=metric.label, logical_type=logical,
                             nullable=contract.family != 'row_count', unit=contract.unit))
    return result


def materialize(program, execution_id, observed, diagnostics, as_of):
    ir = program.ir
    n, nulls, actual_entities = diagnostics
    expected = None if ir.coverage is None else len(ir.coverage.expected_domain)
    snapshot = ir.operator == 'period_end'
    missing = nulls
    if snapshot and expected is not None:
        require(actual_entities <= expected, 'stale_source')
        missing += expected - actual_entities
    truncated = len(observed) > ir.limit
    empty = n == 0 if not snapshot or expected is None else expected == 0
    status = ('truncated' if truncated else 'coverage_unknown' if snapshot and expected is None
              else 'incomplete' if missing else 'empty' if empty else 'complete')
    reason = {'truncated': 'result_limit', 'coverage_unknown': 'unknown_entity_domain',
              'incomplete': 'missing_source_cells', 'empty': 'empty_input', 'complete': None}[status]
    rows, quality = [], []
    for raw in observed[:ir.limit]:
        values, count, group_missing = list(raw[:-2]), raw[-2], raw[-1]
        if snapshot and not ir.dimension_ids and (missing or expected is None):
            values[-1] = None
        if values[-1] is not None:
            cell_status = 'complete'
        elif count == 0:
            cell_status = 'incomplete' if snapshot and not ir.dimension_ids and missing else 'missing'
        else:
            cell_status = 'incomplete'
        if snapshot and not ir.dimension_ids and expected is None:
            cell_status = 'incomplete'
        quality.append(CellQuality(row_index=len(rows), field_id='value', status=cell_status))
        rows.append(values)
    completeness = Completeness(status=status, expected_entities=expected if snapshot else None,
        observed_entities=actual_entities if snapshot else None, missing_cells=missing, reason_code=reason)
    result = ResultEnvelope(**envelope('result_envelope', new_id('result'), ir.workspace_id),
        execution_id=execution_id, query_id=ir.object_id, data_revision=program.metadata.snapshot.data_revision,
        pins=program.pins, as_of=as_of, columns=columns(program), rows=rows, row_count=len(rows),
        completeness=completeness, cell_quality=quality, authorization_fingerprint=program.scope.fingerprint)
    validate_domain('ResultEnvelope', result.model_dump(mode='json'), {
        'QueryIR': ir.model_dump(mode='json'), 'CatalogRelease': program.metadata.catalog.model_dump(mode='json')})
    return result
