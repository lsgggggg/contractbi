"""Deterministic single-fact SQL. Diagnostics see the entire governed input."""
from dataclasses import dataclass
from openbi.domain.contracts import (Ok, Err, CompilationOutput, ExecutionBundle, QueryEvidence,
    DateParam, StringParam, BoundParameter, QueryIR, AuthorizedScope, VersionPins)
from openbi.storage.repositories import envelope, new_id
from openbi.storage.errors import StateError, info
from openbi.domain.semantics import validate_domain
from openbi.planning.validate import require, Metadata, validate_proposal
from .parameters import Parameters
from .ast import ast_hash, parse
from .capabilities import COMPILER_VERSION, RENDERER_VERSION


def quote(identifier: str) -> str:
    require(bool(identifier) and '\x00' not in identifier, 'unsafe_sql')
    return '"' + identifier.replace('"', '""') + '"'


@dataclass(frozen=True)
class Program:
    sql: str
    parameters: tuple[BoundParameter, ...]
    diagnostic_sql: str
    diagnostic_parameters: tuple[BoundParameter, ...]
    ir: QueryIR
    metadata: Metadata
    scope: AuthorizedScope
    pins: VersionPins


def generate(ir, metadata, scope, pins):
    contract = metadata.contract(ir.metric_id)
    table_id = contract.expression.table_id if contract.expression.kind == 'rows' else contract.expression.field.table_id
    table = next(t for t in metadata.snapshot.tables if t.table_id == table_id)
    require(table.uniqueness == 'verified_full', 'stale_source')
    dims = {d.dimension_id: d for d in metadata.catalog.dimensions}
    columns = {c.column_id: c for c in table.columns}
    allowed_scope = next(s for s in metadata.connection.scope if s.table_id == table_id)
    require(set(scope.dependency_columns) <= set(allowed_scope.column_ids), 'access_denied')
    def dimension(name):
        d = dims[name]
        require(d.field.table_id == table_id, 'unsupported_query_shape')
        require(d.field.column_id in scope.dependency_columns, 'access_denied')
        return quote(columns[d.field.column_id].physical_name)
    metric = None if contract.expression.kind == 'rows' else quote(columns[contract.expression.field.column_id].physical_name)
    if metric is not None:
        require(contract.expression.field.column_id in scope.dependency_columns, 'access_denied')
    projected = sorted(scope.dependency_columns)
    p = Parameters()
    time_column = dimension(ir.time.field_dimension_id)
    if ir.operator == 'period_end':
        where = time_column + ' = ' + p.add(DateParam(type='date', value=ir.time.end), 'user')
    else:
        where = time_column + ' >= ' + p.add(DateParam(type='date', value=ir.time.start), 'user')
        where += ' AND ' + time_column + ' <= ' + p.add(DateParam(type='date', value=ir.time.end), 'user')
    for predicates, origin in ((ir.filters, 'user'), (scope.row_predicates, 'policy')):
        for predicate in predicates:
            field = dimension(predicate.dimension_id)
            if predicate.op == 'eq':
                where += ' AND ' + field + ' = ' + p.add(predicate.value, origin)
            else:
                where += ' AND ' + field + ' IN (' + ','.join(p.add(v, origin) for v in predicate.values) + ')'
    source = 'WITH s AS (SELECT ' + ','.join(quote(columns[c].physical_name) for c in projected)
    source += ' FROM ' + quote(table.physical_schema) + '.' + quote(table.physical_name) + ' WHERE ' + where + ') '
    nulls = '0' if metric is None else 'COUNT(*) - COUNT(' + metric + ')'
    value = 'COUNT(*)' if metric is None else 'CASE WHEN COUNT(*) = 0 OR COUNT(' + metric + ') <> COUNT(*) THEN NULL ELSE SUM(' + metric + ') END'
    entity = next((d.dimension_id for d in metadata.catalog.dimensions if d.dimension_id in contract.grain
                   and d.dimension_id != contract.time.dimension_id), None)
    observed = '0' if ir.operator != 'period_end' else 'COUNT(DISTINCT ' + dimension(entity) + ')'
    diagnostic = source + 'SELECT COUNT(*) AS n, ' + nulls + ' AS missing, ' + observed + ' AS observed FROM s'
    diagnostic_params = tuple(p.values)
    group = [dimension(d) for d in ir.dimension_ids]
    select = ','.join(field + ' AS ' + quote(d) for field, d in zip(group, ir.dimension_ids))
    main = 'SELECT ' + (select + ',' if select else '') + value + ' AS value, COUNT(*) AS n, ' + nulls + ' AS missing FROM s'
    if group:
        main += ' GROUP BY ' + ','.join(group)
    if ir.operator == 'period_end' and group and ir.coverage is not None:
        require(ir.dimension_ids == [ir.coverage.dimension_id], 'unsupported_query_shape')
        for member in ir.coverage.expected_domain:
            label = p.add(StringParam(type='string', value=member), 'system')
            test = p.add(StringParam(type='string', value=member), 'system')
            main += ' UNION ALL SELECT ' + label + ', NULL, 0, 1 WHERE NOT EXISTS (SELECT 1 FROM s WHERE ' + dimension(entity) + ' = ' + test + ')'
    ordering = ','.join(quote(o.field_id) + ' ' + o.direction.upper() for o in ir.order_by)
    main = source + main + (' ORDER BY ' + ordering if ordering else '') + ' LIMIT ' + str(ir.limit + 1)
    parse(main); parse(diagnostic)
    return Program(main, tuple(p.values), diagnostic, diagnostic_params, ir, metadata, scope, pins)


class Compiler:
    def __init__(self, planner, settings):
        self.planner, self.settings = planner, settings
        self._programs = {}

    def compile(self, ir, catalog, scope):
        try:
            plan, proposal, approved_catalog, context = self.planner.approved(ir)
            require(catalog == approved_catalog and context == scope.context, 'access_denied')
            require(plan.pins.compiler_version == COMPILER_VERSION and plan.pins.renderer_version == RENDERER_VERSION,
                    'stale_catalog')
            metadata = self.planner.repository.metadata(context, catalog, plan.pins)
            validate_proposal(proposal, catalog, metadata)
            fresh = self.planner.repository.scope(context, proposal, metadata)
            require(fresh == scope, 'stale_authorization')
            program = generate(ir, metadata, scope, plan.pins)
            bundle = ExecutionBundle(**envelope('execution_bundle', new_id('bundle'), ir.workspace_id),
                plan_id=ir.plan_id, query_id=ir.object_id, connection_id=metadata.connection.object_id,
                dialect='duckdb', sql_template=program.sql, parameters=list(program.parameters), pins=plan.pins,
                authorization_fingerprint=scope.fingerprint, ast_hash=ast_hash(program.sql),
                timeout_ms=self.settings.timeout_ms, max_rows=ir.limit, probe_max_rows=ir.limit + 1,
                max_bytes=self.settings.max_bytes)
            validate_domain('ExecutionBundle', bundle.model_dump(mode='json'))
            evidence = QueryEvidence(**envelope('query_evidence', new_id('evidence'), ir.workspace_id),
                query_id=ir.object_id, plan_id=ir.plan_id, metric_ids=[ir.metric_id], contract_ids=plan.contract_ids,
                pins=plan.pins, dialect='duckdb', sql_template=None,
                parameter_names=[p.name for p in program.parameters], explanation_codes=[contract_code(ir.operator)],
                ast_hash=bundle.ast_hash, redacted=True)
            self._programs[bundle.object_id] = (bundle, program)
            return Ok(kind='ok', value=CompilationOutput(bundle=bundle, evidence=evidence))
        except StateError as error:
            return Err(kind='error', error=info(error.code))
        except (ValueError, KeyError, StopIteration):
            return Err(kind='error', error=info('invalid_bindings'))


def contract_code(operator):
    return {'sum': 'sum_confirmed_flow', 'count': 'count_rows', 'period_end': 'exact_period_end'}[operator]
