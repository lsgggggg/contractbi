"""Rebuild and reparse approved IR immediately before driver invocation."""
from openbi.planning.validate import require
from openbi.storage.errors import StateError
from .ast import equivalent, ast_hash
from .duckdb import generate


def verify(compiler, bundle, context):
    entry = compiler._programs.get(bundle.object_id)
    require(entry is not None, 'unsafe_sql')
    original, program = entry
    require(context == program.scope.context, 'stale_authorization')
    plan, proposal, catalog, approved_context = compiler.planner.approved(program.ir)
    metadata = compiler.planner.repository.metadata(context, catalog, plan.pins)
    scope = compiler.planner.repository.scope(context, proposal, metadata)
    require(scope == program.scope, 'stale_authorization')
    expected = generate(program.ir, metadata, scope, plan.pins)
    equivalent(bundle.sql_template, expected.sql)
    equivalent(program.diagnostic_sql, expected.diagnostic_sql)
    require(bundle == original and bundle.parameters == list(expected.parameters) and
            bundle.ast_hash == ast_hash(bundle.sql_template), 'unsafe_sql')
    require(bundle.max_rows == program.ir.limit and bundle.probe_max_rows == program.ir.limit + 1, 'unsafe_sql')
    return expected
