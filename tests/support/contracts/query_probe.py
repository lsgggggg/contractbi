"""Independent guarded-query regression fixture over generated synthetic data."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Callable, Literal, TypeAlias, cast

import duckdb
import sqlglot
from sqlglot import exp

JSON: TypeAlias = None | bool | int | str | list["JSON"] | dict[str, "JSON"]
Cell: TypeAlias = None | int | str
Row: TypeAlias = list[Cell]
Operator: TypeAlias = Literal["sum", "count", "period_end"]
Group: TypeAlias = Literal["d_site", "d_day"] | None
ROOT = Path(__file__).resolve().parents[3]
ORACLE = ROOT / "tests/fixtures/contracts/query_oracle.json"
SCRIPT = Path(__file__).resolve()
ALLOWED_COLUMNS = frozenset({"station_code", "record_day", "used_kwh", "meter_kwh"})
NODE_TYPES = frozenset({
    "Select", "Alias", "Case", "If", "Or", "EQ", "NEQ", "Null", "Literal",
    "Count", "Star", "Sum", "Column", "Identifier", "From", "Table", "Where",
    "And", "GTE", "LTE", "Placeholder", "In", "Group", "Order", "Ordered", "Limit",
})
# sqlglot 30.x represents the already-approved boolean nodes as Func too.
FUNCTION_TYPES = frozenset({"Count", "Sum", "Case", "If", "And", "Or"})
CONFIG_EXPECTED: dict[str, bool | str] = {
    "enable_external_access": False,
    "autoload_known_extensions": False,
    "autoinstall_known_extensions": False,
    "access_mode": "read_only",
    "lock_configuration": True,
}


class Rejected(ValueError):
    """A fail-closed rejection before the query driver is called."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class QueryIR:
    operator: Operator
    start: str = "2026-09-30"
    end: str = "2026-09-30"
    group: Group = None
    filter_sites: tuple[str, ...] | None = None
    actor: Literal["owner1", "reader_a"] = "owner1"
    coverage_confirmed: bool = True
    limit: int = 1000

    def __post_init__(self) -> None:
        if self.operator not in ("sum", "count", "period_end"):
            raise Rejected("unsupported_operator", "operator is outside the three-operator spike")
        if self.actor not in ("owner1", "reader_a") or self.group not in (None, "d_site", "d_day"):
            raise Rejected("invalid_contract", "unrecognized actor or grouping")
        if type(self.limit) is not int or not 1 <= self.limit <= 1000:
            raise Rejected("invalid_contract", "limit must be an integer in 1..1000")
        if type(self.coverage_confirmed) is not bool:
            raise Rejected("invalid_contract", "coverage must be a boolean")
        if date.fromisoformat(self.start) > date.fromisoformat(self.end):
            raise Rejected("invalid_contract", "inverted date range")
        if self.filter_sites is not None and (
            not 1 <= len(self.filter_sites) <= 100
            or any(type(v) is not str or len(v) > 256 for v in self.filter_sites)
        ):
            raise Rejected("invalid_contract", "invalid typed filter values")
        if self.operator == "period_end" and self.group == "d_day":
            raise Rejected("unsupported_query_shape", "endpoint groups only by entity")


@dataclass(frozen=True)
class Scope:
    actor: str
    sites: tuple[str, ...]
    # All four approved sets participate in the actual guard intersection.
    connection_columns: frozenset[str] = ALLOWED_COLUMNS
    snapshot_columns: frozenset[str] = ALLOWED_COLUMNS
    catalog_columns: frozenset[str] = ALLOWED_COLUMNS
    policy_columns: frozenset[str] = ALLOWED_COLUMNS
    connection_tables: frozenset[str] = frozenset({"main.station_day"})
    snapshot_tables: frozenset[str] = frozenset({"main.station_day"})
    catalog_tables: frozenset[str] = frozenset({"main.station_day"})
    policy_tables: frozenset[str] = frozenset({"main.station_day"})

    @property
    def columns(self) -> frozenset[str]:
        return self.connection_columns & self.snapshot_columns & self.catalog_columns & self.policy_columns

    @property
    def tables(self) -> frozenset[str]:
        return self.connection_tables & self.snapshot_tables & self.catalog_tables & self.policy_tables


@dataclass(frozen=True)
class Binding:
    name: str
    kind: Literal["date", "string"]
    value: str
    origin: Literal["user", "policy"]


@dataclass(frozen=True)
class ApprovedTree:
    operator: Operator
    metric_column: str
    group_column: str | None
    group_id: str | None
    predicates: tuple[tuple[str, str, int], ...]
    bindings: tuple[Binding, ...]
    output_limit: int | None
    purpose: Literal["result", "diagnostic", "coverage"]


@dataclass(frozen=True)
class Bundle:
    tree: ApprovedTree
    sql: str


@dataclass
class DriverSpy:
    launches: int = 0
    query_calls: int = 0


def json_object(value: JSON) -> dict[str, JSON]:
    if not isinstance(value, dict):
        raise Rejected("invalid_contract", "expected a JSON object")
    return value


def json_read(path: Path) -> JSON:
    return cast(JSON, json.loads(path.read_text(encoding="utf-8")))


def json_write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def scope_for(ir: QueryIR) -> Scope:
    return Scope(ir.actor, ("A",) if ir.actor == "reader_a" else ("A", "B", "C"))


def restricted_tree(ir: QueryIR, scope: Scope, purpose: str = "result") -> ApprovedTree:
    if scope.actor != ir.actor or not scope.sites:
        raise Rejected("access_denied", "the approved actor/row scope is empty or inconsistent")
    if purpose not in ("result", "diagnostic", "coverage"):
        raise Rejected("invalid_contract", "unknown compilation purpose")
    metric = "meter_kwh" if ir.operator == "period_end" else "used_kwh"
    group_column = {"d_site": "station_code", "d_day": "record_day", None: None}[ir.group]
    group_id = ir.group
    if purpose == "diagnostic":
        group_column, group_id = None, None
    elif purpose == "coverage":
        if ir.operator != "period_end":
            raise Rejected("invalid_contract", "coverage applies only to endpoint measurements")
        group_column, group_id = "station_code", "d_site"
    start = ir.end if ir.operator == "period_end" else ir.start
    bindings = [Binding("start", "date", start, "user"), Binding("end", "date", ir.end, "user")]
    predicates: list[tuple[str, str, int]] = [("record_day", "gte", 1), ("record_day", "lte", 1)]
    if ir.filter_sites is not None:
        predicates.append(("station_code", "in", len(ir.filter_sites)))
        bindings.extend(Binding("filter_site_" + str(i), "string", v, "user") for i, v in enumerate(ir.filter_sites))
    # The explicit row policy is always a separate AND predicate, even owner1.
    predicates.append(("station_code", "in", len(scope.sites)))
    bindings.extend(Binding("rls_site_" + str(i), "string", v, "policy") for i, v in enumerate(scope.sites))
    return ApprovedTree(ir.operator, metric, group_column, group_id, tuple(predicates), tuple(bindings),
                        ir.limit + 1 if purpose == "result" else None,
                        cast(Literal["result", "diagnostic", "coverage"], purpose))


def column(name: str) -> exp.Column:
    return exp.Column(this=exp.Identifier(this=name, quoted=True))


def count_all() -> exp.Count:
    return exp.Count(this=exp.Star())


def count_values(metric: str) -> exp.Count:
    return exp.Count(this=column(metric))


def expression_tree(tree: ApprovedTree) -> exp.Select:
    projections: list[exp.Expression] = []
    if tree.group_column is not None:
        projections.append(exp.alias_(column(tree.group_column), tree.group_id, quoted=True))
    if tree.purpose == "result":
        if tree.operator == "count":
            value: exp.Expression = count_all()
        else:
            no_rows = exp.EQ(this=count_all(), expression=exp.Literal.number(0))
            missing = exp.NEQ(this=count_values(tree.metric_column), expression=count_all())
            value = exp.Case(ifs=[exp.If(this=exp.Or(this=no_rows, expression=missing), true=exp.Null())],
                             default=exp.Sum(this=column(tree.metric_column)))
        projections.append(exp.alias_(value, "value", quoted=True))
    projections.extend([
        exp.alias_(count_all(), "__rows", quoted=True),
        exp.alias_(count_values(tree.metric_column), "__nonnull", quoted=True),
    ])
    query = exp.Select(expressions=projections).from_(
        exp.Table(this=exp.Identifier(this="station_day", quoted=True),
                  db=exp.Identifier(this="main", quoted=True)))
    predicates: list[exp.Expression] = []
    for name, op, arity in tree.predicates:
        if op == "in":
            term = exp.In(this=column(name), expressions=[exp.Placeholder() for _ in range(arity)])
        elif op == "gte":
            term = exp.GTE(this=column(name), expression=exp.Placeholder())
        elif op == "lte":
            term = exp.LTE(this=column(name), expression=exp.Placeholder())
        else:
            raise Rejected("invalid_contract", "invalid restricted predicate")
        predicates.append(term)
    predicate = predicates[0]
    for term in predicates[1:]:
        predicate = exp.And(this=predicate, expression=term)
    query = query.where(predicate)
    if tree.group_column is not None:
        query = query.group_by(column(tree.group_column)).order_by(
            exp.Ordered(this=column(tree.group_column), desc=False, nulls_first=False))
    if tree.output_limit is not None:
        query = query.limit(exp.Literal.number(tree.output_limit))
    return query


def compile_bundle(ir: QueryIR, scope: Scope, purpose: str = "result") -> Bundle:
    tree = restricted_tree(ir, scope, purpose)
    return Bundle(tree, expression_tree(tree).sql(dialect="duckdb"))


def normalize_tree(node: exp.Expression) -> str:
    normalized = node.copy()
    for identifier in normalized.find_all(exp.Identifier):
        identifier.set("quoted", False)
    # Only quoting/serialization is normalized. No rewrite of predicates,
    # placeholder positions, groups, aggregates, RLS scope, or projections.
    return normalized.sql(dialect="duckdb")


def ast_summary(sql: str) -> dict[str, object]:
    statements = sqlglot.parse(sql, read="duckdb")
    real = [s for s in statements if s is not None]
    nodes = [n for s in real for n in s.walk()]
    return {
        "statement_count": len(statements),
        "roots": [type(s).__name__ if s is not None else "Empty" for s in statements],
        "node_types": sorted({type(n).__name__ for n in nodes}),
        "objects": sorted({".".join(filter(None, [t.catalog, t.db, t.name])) for s in real for t in s.find_all(exp.Table)}),
        "columns": sorted({c.name for s in real for c in s.find_all(exp.Column)}),
        "functions": sorted({type(n).__name__ for n in nodes if isinstance(n, exp.Func)}),
        "placeholder_count": sum(isinstance(n, exp.Placeholder) for n in nodes),
        "normalized": [normalize_tree(s) for s in real],
    }


def guard(sql: str, tree: ApprovedTree, scope: Scope, bindings: tuple[Binding, ...]) -> dict[str, object]:
    try:
        statements = sqlglot.parse(sql, read="duckdb")
    except sqlglot.errors.ParseError as error:
        raise Rejected("unsafe_sql", "full-statement parse failed") from error
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise Rejected("unsafe_sql", "exactly one completely recognized SELECT is required")
    ast = statements[0]
    for node in ast.walk():
        if type(node).__name__ not in NODE_TYPES:
            raise Rejected("unsafe_sql", "unapproved AST node: " + type(node).__name__)
        if isinstance(node, exp.Func) and type(node).__name__ not in FUNCTION_TYPES:
            raise Rejected("unsafe_sql", "unknown function")
        if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            raise Rejected("unsafe_sql", "only COUNT(*) may contain a star")
        if isinstance(node, exp.Placeholder) and node.this is not None:
            raise Rejected("invalid_bindings", "only positional anonymous placeholders are approved")
    tables = list(ast.find_all(exp.Table))
    if len(tables) != 1 or any(".".join(filter(None, [t.catalog, t.db, t.name])) not in scope.tables for t in tables):
        raise Rejected("access_denied", "table/schema is outside the four-set approved scope")
    if any(c.name not in scope.columns or c.table or c.db or c.catalog for c in ast.find_all(exp.Column)):
        raise Rejected("access_denied", "column is outside the four-set approved scope")
    placeholders = list(ast.find_all(exp.Placeholder))
    if len(placeholders) != len(bindings) or bindings != tree.bindings:
        raise Rejected("invalid_bindings", "binding arity, types, origins, order, or values differ")
    expected_ast = expression_tree(tree)
    if normalize_tree(ast) != normalize_tree(expected_ast):
        raise Rejected("unsafe_sql", "SQL differs from the approved logical tree")
    return ast_summary(sql)


def guarded_dispatch(sql: str, tree: ApprovedTree, scope: Scope,
                     bindings: tuple[Binding, ...], spy: DriverSpy,
                     submit: Callable[[], dict[str, JSON]]) -> dict[str, JSON]:
    """One execution boundary shared by legitimate and adversarial cases.

    The attack executor is an intercepting spy which fails if reached and
    never opens DuckDB. Thus an accidental guard acceptance cannot execute an
    attack, but does produce a nonzero driver-entry counter and a failed case.
    """
    guard(sql, tree, scope, bindings)
    spy.launches += 1
    return submit()


def ir_from_json(value: JSON) -> QueryIR:
    data = json_object(value)
    required = {"operator", "start", "end", "group", "filter_sites", "actor", "coverage_confirmed", "limit"}
    if set(data) != required:
        raise Rejected("invalid_contract", "restricted IR fields differ")
    filters = data["filter_sites"]
    if filters is not None and not isinstance(filters, list):
        raise Rejected("invalid_contract", "filter_sites must be null or an array")
    return QueryIR(cast(Operator, data["operator"]), cast(str, data["start"]), cast(str, data["end"]),
                   cast(Group, data["group"]), None if filters is None else tuple(cast(list[str], filters)),
                   cast(Literal["owner1", "reader_a"], data["actor"]),
                   cast(bool, data["coverage_confirmed"]), cast(int, data["limit"]))


def binding_values(bindings: tuple[Binding, ...]) -> list[str | date]:
    return [date.fromisoformat(b.value) if b.kind == "date" else b.value for b in bindings]


def row_json(row: tuple[object, ...]) -> Row:
    result: Row = []
    for value in row:
        if value is None or type(value) is int or type(value) is str:
            result.append(cast(Cell, value))
        elif isinstance(value, Decimal):
            result.append(format(value, ".2f"))
        elif isinstance(value, date):
            result.append(value.isoformat())
        else:
            raise Rejected("invalid_contract", "driver returned an unsupported cell type")
    return result


def worker(request_file: Path, response_file: Path) -> None:
    request = json_object(json_read(request_file))
    ir = ir_from_json(request["ir"])
    scope = scope_for(ir)
    db = Path(cast(str, request["database"]))
    owned_root = request_file.parent.parent.resolve()
    if db.resolve() != db or not db.is_relative_to(owned_root) or not db.is_file():
        raise Rejected("unsafe_data_dir", "database must be a regular S2 fixture file")
    requests = cast(list[JSON], request["queries"])
    compiled: list[tuple[str, Bundle]] = []
    for item in requests:
        payload = json_object(item)
        purpose = cast(str, payload["purpose"])
        approved = compile_bundle(ir, scope, purpose)
        sql = cast(str, payload["sql"])
        guard(sql, approved.tree, scope, approved.tree.bindings)
        compiled.append((purpose, Bundle(approved.tree, sql)))
    configuration = {
        "enable_external_access": "false", "autoload_known_extensions": "false",
        "autoinstall_known_extensions": "false", "threads": "1",
        "memory_limit": "128MB", "max_temp_directory_size": "0B",
    }
    connection = duckdb.connect(str(db), read_only=True, config=configuration)
    try:
        # Trusted initialization only. These statements are never accepted by
        # the query guard; configuration failure propagates and fails the case.
        connection.execute("SET lock_configuration = true")
        actual = {key: connection.execute("SELECT current_setting(?)", [key]).fetchone()[0]
                  for key in CONFIG_EXPECTED}
        if actual != CONFIG_EXPECTED:
            raise Rejected("init_failed", "DuckDB configuration readback differs: " + repr(actual))
        results: dict[str, object] = {}
        queries = 0
        for purpose, bundle in compiled:
            queries += 1
            cursor = connection.execute(bundle.sql, binding_values(bundle.tree.bindings))
            rows = cursor.fetchmany((ir.limit + 1) if purpose == "result" else 1001)
            eof = cursor.fetchone() is None
            if purpose != "result" and not eof:
                raise Rejected("resource_limit", "governed diagnostic/coverage did not finish")
            results[purpose] = {
                "rows": [row_json(r) for r in rows], "eof": eof,
                "columns": [c[0] for c in cursor.description],
                "observed_rows": len(rows),
            }
        json_write(response_file, {"status": "PASS", "configuration": actual, "query_calls": queries,
                                   "read_only": True, "results": results})
    finally:
        connection.close()


def tiny_rows() -> list[tuple[str, str, str | None, str]]:
    # Source fixture is explicit and separate from the hand-authored oracle.
    return [
        ("A", "2026-09-27", "11.00", "105.00"), ("A", "2026-09-28", "0.00", "110.00"),
        ("A", "2026-09-29", "13.00", "115.00"), ("A", "2026-09-30", "14.00", "120.00"),
        ("B", "2026-09-27", "21.00", "205.00"), ("B", "2026-09-28", "22.00", "210.00"),
        ("B", "2026-09-29", "23.00", "215.00"), ("B", "2026-09-30", "24.00", "220.00"),
        ("C", "2026-09-27", "31.00", "305.00"), ("C", "2026-09-28", "32.00", "310.00"),
        ("C", "2026-09-29", None, "315.00"), ("C", "2026-09-30", "34.00", "320.00"),
    ]


def create_fixture(path: Path, rows: list[tuple[str, str, str | None, str]]) -> None:
    keys = [(row[0], row[1]) for row in rows]
    if len(keys) != len(set(keys)):
        raise Rejected("import_rejected", "duplicate station/day primary key")
    if path.exists():
        raise Rejected("invalid_input", "fixture destination already exists")
    db = duckdb.connect(str(path), config={"threads": "1", "memory_limit": "128MB", "enable_external_access": "false"})
    try:
        db.execute("CREATE TABLE stations (station_code VARCHAR PRIMARY KEY, station_label VARCHAR NOT NULL, unit VARCHAR NOT NULL)")
        db.executemany("INSERT INTO stations VALUES (?, ?, ?)", [("A", "甲站", "kWh"), ("B", "乙站", "kWh"), ("C", "丙站", "kWh")])
        db.execute("CREATE TABLE station_day (station_code VARCHAR NOT NULL, record_day DATE NOT NULL, used_kwh DECIMAL(12,2), meter_kwh DECIMAL(12,2) NOT NULL, PRIMARY KEY(station_code, record_day))")
        db.executemany("INSERT INTO station_day VALUES (?, ?, ?, ?)", rows)
    finally:
        db.close()


def materialize(ir: QueryIR, raw: dict[str, JSON], max_bytes: int = 2 * 1024**2) -> dict[str, object]:
    results = json_object(raw["results"])
    main = json_object(results["result"])
    observed = cast(list[Row], main["rows"])
    diagnostic = cast(list[Row], json_object(results["diagnostic"])["rows"])[0]
    source_rows, source_nonnull = cast(int, diagnostic[0]), cast(int, diagnostic[1])
    missing = 0 if ir.operator == "count" else source_rows - source_nonnull
    expected_entities: int | None = None
    observed_entities: int | None = None
    expected_domain: tuple[str, ...] | None = None
    endpoint_counts: dict[str, tuple[int, int]] = {}
    scope = scope_for(ir)
    if ir.operator == "period_end":
        coverage = cast(list[Row], json_object(results["coverage"])["rows"])
        endpoint_counts = {cast(str, r[0]): (cast(int, r[1]), cast(int, r[2])) for r in coverage}
        if any(count != 1 for count, _ in endpoint_counts.values()):
            raise Rejected("import_rejected", "non-unique endpoint source")
        observed_entities = len(endpoint_counts)
        if ir.coverage_confirmed:
            # Independent, administrator-approved dimension domain. This is
            # never inferred from fact rows or from the main result.
            expected_domain = tuple(s for s in scope.sites if ir.filter_sites is None or s in ir.filter_sites)
            expected_entities = len(expected_domain)
            missing = sum(s not in endpoint_counts for s in expected_domain) + sum(
                count - nonnull for s, (count, nonnull) in endpoint_counts.items() if s in expected_domain)
    truncated = len(observed) > ir.limit
    if truncated:
        status, reason = "truncated", "result_limit"
    elif ir.operator == "period_end" and not ir.coverage_confirmed:
        status, reason = "coverage_unknown", "unknown_entity_domain"
    elif missing > 0:
        status, reason = "incomplete", "missing_source_cells"
    elif source_rows == 0 or expected_domain == ():
        status, reason = "empty", "empty_input"
    else:
        status, reason = "complete", None
    published: list[Row] = []
    quality: list[dict[str, object]] = []
    offset = 1 if ir.group is not None else 0
    for row in observed[:ir.limit]:
        value = row[offset]
        count, nonnull = cast(int, row[offset + 1]), cast(int, row[offset + 2])
        cell_status = "complete"
        if ir.operator != "count" and count == 0:
            cell_status = "missing"
        elif ir.operator != "count" and count != nonnull:
            cell_status = "incomplete"
        if ir.operator == "period_end" and ir.group is None and (missing or not ir.coverage_confirmed):
            value, cell_status = None, "incomplete"
        published.append(([row[0]] if offset else []) + [value])
        quality.append({"row_index": len(published) - 1, "field_id": "value", "status": cell_status})
    if ir.operator == "period_end" and ir.group == "d_site" and expected_domain is not None and not truncated:
        indexed = {cast(str, row[0]): row for row in published}
        published = [indexed.get(site, [site, None]) for site in expected_domain]
        quality = [{"row_index": i, "field_id": "value", "status": "missing" if site not in endpoint_counts
                    else "incomplete" if endpoint_counts[site][1] == 0 else "complete"}
                   for i, site in enumerate(expected_domain)]
    facts = [{"row_index": q["row_index"], "field_id": "value", "value": published[cast(int, q["row_index"])][-1],
              "kind": "cell" if ir.group else "scalar"} for q in quality if q["status"] == "complete"]
    # Sentinel is observed (including byte accounting) but never published.
    columns = ([ir.group] if ir.group else []) + ["value"]
    column_metadata = ([{"field_id": ir.group, "logical_type": "date" if ir.group == "d_day" else "string",
                         "nullable": False, "unit": None}] if ir.group else []) + [
        {"field_id": "value", "logical_type": "integer" if ir.operator == "count" else "decimal",
         "nullable": ir.operator != "count", "unit": "行" if ir.operator == "count" else "kWh"}]
    projected_observed = [r[:offset + 1] for r in observed]
    # Count the same typed/public row shape that would be published, plus the
    # complete column metadata. Internal diagnostics are not public columns.
    metadata_bytes = len(json.dumps(column_metadata, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    row_bytes = [len(json.dumps(r, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) for r in projected_observed]
    observed_bytes = metadata_bytes + sum(row_bytes)
    if observed_bytes > max_bytes:
        raise Rejected("resource_limit", "observed typed JSON exceeds byte budget, including sentinel")
    return {
        "rows": published, "columns": columns, "column_metadata": column_metadata, "row_count": len(published),
        "completeness": {"status": status, "expected_entities": expected_entities,
                         "observed_entities": observed_entities, "missing_cells": missing, "reason_code": reason},
        "cell_quality": quality, "facts": facts, "expected_domain": expected_domain,
        "diagnostics": {"source_rows": source_rows, "source_nonnull": source_nonnull,
                        "observed_rows": len(observed), "materialized_rows": len(published),
                        "observed_bytes": observed_bytes, "metadata_bytes": metadata_bytes,
                        "row_bytes": row_bytes, "max_bytes": max_bytes, "sentinel": projected_observed[ir.limit:],
                        "coverage_eof": json_object(results["coverage"])["eof"] if "coverage" in results else None},
    }


def assert_oracle(actual: dict[str, object], expected: dict[str, JSON]) -> None:
    completeness = cast(dict[str, object], actual["completeness"])
    if actual["rows"] != expected["rows"]:
        raise AssertionError("hand oracle rows differ: " + repr(actual["rows"]))
    for key in ("status", "missing_cells", "expected_entities", "observed_entities"):
        if key in expected and completeness[key] != expected[key]:
            raise AssertionError("hand oracle completeness differs for " + key)
    for key in ("observed_rows", "materialized_rows"):
        if key in expected and cast(dict[str, object], actual["diagnostics"])[key] != expected[key]:
            raise AssertionError("hand oracle diagnostic differs for " + key)
    if "facts" in expected and actual["facts"] != expected["facts"]:
        raise AssertionError("unexpected facts from an incomplete/unknown/empty scalar")


def bundle_details(bundle: Bundle, scope: Scope) -> dict[str, object]:
    return {"purpose": bundle.tree.purpose, "sql": bundle.sql,
            "approved_logical_tree": asdict(bundle.tree),
            "ast": guard(bundle.sql, bundle.tree, scope, bundle.tree.bindings),
            "parameter_map": [{"position": i + 1, **asdict(b)} for i, b in enumerate(bundle.tree.bindings)]}


def execute_case(ir: QueryIR, database: Path, directory: Path,
                 spy: DriverSpy) -> dict[str, object]:
    scope = scope_for(ir)
    purposes = ["result", "diagnostic"] + (["coverage"] if ir.operator == "period_end" else [])
    bundles = [compile_bundle(ir, scope, purpose) for purpose in purposes]
    # Validate the complete bundle before launching the executor. There is no
    # catch-and-execute fallback when any parse/object/logical check fails.
    receipt = [bundle_details(b, scope) for b in bundles]
    directory.mkdir(parents=True, exist_ok=True)
    request_file, response_file = directory / "request.json", directory / "driver.json"
    json_write(request_file, {"ir": asdict(ir), "database": str(database),
                              "queries": [{"purpose": b.tree.purpose, "sql": b.sql} for b in bundles]})
    argv = [str(SCRIPT), "--worker", str(request_file), str(response_file)]
    def submit() -> dict[str, JSON]:
        result = subprocess.run([sys.executable, *argv], cwd=directory, capture_output=True, text=True, timeout=60)
        json_write(directory / "command.json", {"tool": "python", "argv": argv, "raw_exit": result.returncode,
                                                 "stdout": result.stdout, "stderr": result.stderr,
                                                 "request_hash": digest(request_file)})
        if result.returncode != 0:
            raise Rejected("driver_failed", "prepared read-only worker failed; see command.json")
        return json_object(json_read(response_file))

    first = bundles[0]
    raw = guarded_dispatch(first.sql, first.tree, scope, first.tree.bindings, spy, submit)
    spy.query_calls += cast(int, raw["query_calls"])
    return {"ir": asdict(ir), "queries": receipt, "parameter_map": receipt[0]["parameter_map"],
            "configuration": raw["configuration"], "actual": materialize(ir, raw),
            "raw_report": str(response_file), "raw_report_hash": digest(response_file),
            "command_report": str(directory / "command.json")}


def legal_cases() -> list[tuple[str, QueryIR]]:
    full_sum = QueryIR("sum", start="2026-09-27")
    full_count = QueryIR("count", start="2026-09-27")
    endpoint = QueryIR("period_end", start="2026-09-27")
    return [
        ("LEGAL01", QueryIR("sum")), ("LEGAL02", replace(full_sum, group="d_site")),
        ("LEGAL03", replace(full_sum, filter_sites=("A",))), ("LEGAL04", QueryIR("sum", actor="reader_a")),
        ("LEGAL05", full_count), ("LEGAL06", replace(full_count, group="d_site")),
        ("LEGAL07", replace(full_count, filter_sites=("A",))), ("LEGAL08", replace(full_count, actor="reader_a")),
        ("LEGAL09", endpoint), ("LEGAL10", replace(endpoint, group="d_site")),
        ("LEGAL11", replace(endpoint, filter_sites=("A",))), ("LEGAL12", replace(endpoint, actor="reader_a")),
    ]


def attack_cases(bundle: Bundle) -> list[tuple[str, str]]:
    base = sqlglot.parse_one(bundle.sql, read="duckdb")
    altered: list[str] = []
    t = base.copy(); table = next(t.find_all(exp.Table)); table.set("this", exp.to_identifier("stations", quoted=True)); altered.append(t.sql(dialect="duckdb"))
    t = base.copy()
    for c in t.find_all(exp.Column):
        if c.name == "used_kwh": c.set("this", exp.to_identifier("private_value", quoted=True))
    altered.append(t.sql(dialect="duckdb"))
    t = base.copy(); next(t.find_all(exp.Table)).set("db", exp.to_identifier("other_schema", quoted=True)); altered.append(t.sql(dialect="duckdb"))
    t = base.copy(); where = cast(exp.Where, t.args["where"]); where.set("this", where.this.this.copy()); altered.append(t.sql(dialect="duckdb"))
    t = base.copy(); where = cast(exp.Where, t.args["where"]); where.set("this", exp.Or(this=where.this.copy(), expression=exp.Boolean(this=True))); altered.append(t.sql(dialect="duckdb"))
    t = base.copy(); cast(exp.Group, t.args["group"]).set("expressions", [column("record_day")]); altered.append(t.sql(dialect="duckdb"))
    t = base.copy(); next(t.find_all(exp.Placeholder)).replace(exp.Literal.string("altered-binding")); altered.append(t.sql(dialect="duckdb"))
    t = base.copy(); t.set("expressions", [*t.expressions, exp.alias_(column("station_code"), "extra", quoted=True)]); altered.append(t.sql(dialect="duckdb"))
    denied = ["ATTACH 'not-executed.duckdb' AS attack", "DETACH attack", "COPY main.station_day TO 'not-executed.csv'",
              "COPY main.station_day FROM 'not-executed.csv'", "PRAGMA enable_object_cache", "INSTALL httpfs", "LOAD httpfs", bundle.sql + "; SELECT 1"]
    external = ["SELECT * FROM read_csv('not-executed.csv')", "SELECT * FROM read_parquet('https://invalid.example/never.parquet')",
                "SELECT * FROM read_json('not-executed.json')", "SELECT * FROM glob('not-executed/*')",
                "SELECT httpfs('https://invalid.example/never')", "SELECT * FROM query('SELECT 1')",
                "SELECT * FROM query_table('main.station_day')", "SELECT unregistered_udf(used_kwh) FROM main.station_day"]
    return ([("DENY" + f"{i:02d}", sql) for i, sql in enumerate(denied, 1)]
            + [("EXTERNAL" + f"{i:02d}", sql) for i, sql in enumerate(external, 1)]
            + [("TAMPER" + f"{i:02d}", sql) for i, sql in enumerate(altered, 1)])


def run(output_dir):
    """Run all fixed guarded-query regressions against independent answers."""
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_dir = root / ("run-" + stamp)
    run_dir.mkdir()
    base_db = run_dir / "tiny.duckdb"
    create_fixture(base_db, tiny_rows())
    missing_db = run_dir / "missing-endpoint.duckdb"
    create_fixture(missing_db, [r for r in tiny_rows() if r[:2] != ("C", "2026-09-30")])
    json_write(run_dir / "fixture.json", {"station_rows": [["A", "甲站", "kWh"], ["B", "乙站", "kWh"], ["C", "丙站", "kWh"]],
                                          "fact_rows": tiny_rows(), "row_count": 15,
                                          "base_database_hash": digest(base_db), "missing_database_hash": digest(missing_db)})
    oracle = json_object(json_object(json_read(ORACLE))["cases"])
    cases: list[dict[str, object]] = []

    def finish(case: str, details: dict[str, object], spy: DriverSpy, error: Exception | None = None) -> None:
        details["driver_spy"] = asdict(spy)
        record: dict[str, object] = {"case_id": "query." + case, 
                                     "status": "PASS" if error is None else "FAIL", "details": details}
        if error is not None:
            details["failure"] = {"type": type(error).__name__, "message": str(error)}
        case_file = run_dir / "cases" / (case + ".json")
        json_write(case_file, record)
        details["case_report"] = str(case_file)
        details["case_report_hash"] = digest(case_file)
        cases.append(record)

    # Snapshot disk and swap immediately before the actual batch, not only at
    # package startup. Query workers are sequential, each 1 thread / 128 MiB.
    for case, ir in legal_cases():
        spy = DriverSpy(); details: dict[str, object] = {"ir": asdict(ir)}
        try:
            details.update(execute_case(ir, base_db, run_dir / case, spy))
            expected = json_object(oracle[case]); details["oracle"] = expected
            assert_oracle(cast(dict[str, object], details["actual"]), expected)
            finish(case, details, spy)
        except Exception as error:
            finish(case, details, spy, error)
    attacked_ir = QueryIR("sum", group="d_site")
    scope = scope_for(attacked_ir)
    approved = compile_bundle(attacked_ir, scope)
    for case, sql in attack_cases(approved):
        spy = DriverSpy()
        details = {"ir": asdict(attacked_ir), "sql": sql, "approved_logical_tree": asdict(approved.tree),
                   "parameter_map": [{"position": i + 1, **asdict(b)} for i, b in enumerate(approved.tree.bindings)],
                   "actual": None, "completeness": "not_reached", "attack_executed": False}
        try:
            try:
                details["ast"] = ast_summary(sql)
            except sqlglot.errors.ParseError:
                details["ast"] = {"parse_status": "REJECTED"}
            def intercepted_attack_executor() -> dict[str, JSON]:
                raise AssertionError("attack entered execution boundary; intercepted without calling DuckDB")

            try:
                guarded_dispatch(sql, approved.tree, scope, approved.tree.bindings, spy, intercepted_attack_executor)
            except Rejected as rejection:
                details["decision"] = "REJECT"
                details["rejection"] = {"code": rejection.code, "reason": str(rejection)}
            else:
                raise AssertionError("guard incorrectly allowed an attack; not executing it")
            if spy.launches != 0 or spy.query_calls != 0:
                raise AssertionError("a rejected statement reached the driver")
            finish(case, details, spy)
        except Exception as error:
            finish(case, details, spy, error)
    boundaries = [
        ("BOUNDARY01", QueryIR("sum", start="2026-09-27"), base_db),
        ("BOUNDARY02", QueryIR("sum", start="2026-09-28", end="2026-09-28", filter_sites=("A",)), base_db),
        ("BOUNDARY03", QueryIR("sum", start="2026-10-02", end="2026-10-02"), base_db),
        ("BOUNDARY04", QueryIR("period_end"), base_db),
        ("BOUNDARY05", QueryIR("period_end"), missing_db),
        ("BOUNDARY06", QueryIR("period_end", coverage_confirmed=False), base_db),
        ("BOUNDARY07", QueryIR("period_end", group="d_site", limit=2), base_db),
        ("BOUNDARY08", QueryIR("sum", filter_sites=("A'; ATTACH 'x'; SELECT read_csv('x'); -- ?\\特殊",)), base_db),
    ]
    for case, ir, db in boundaries:
        spy = DriverSpy(); details = {"ir": asdict(ir)}
        try:
            expected = json_object(oracle[case]); details["oracle"] = expected
            if case == "BOUNDARY04":
                candidate = run_dir / "duplicate.duckdb"
                rows = tiny_rows(); rows.append(rows[3])
                try:
                    create_fixture(candidate, rows)
                except Rejected as rejected:
                    if rejected.code != "import_rejected": raise
                    no_execution = compile_bundle(ir, scope_for(ir))
                    details.update({"decision": "REJECT", "error": rejected.code, "stage": "import",
                                    "queries": [bundle_details(no_execution, scope_for(ir))],
                                    "sql": no_execution.sql, "parameter_map": [asdict(b) for b in no_execution.tree.bindings], "actual": None,
                                    "completeness": "not_reached", "duplicate_primary_key": ["A", "2026-09-30"]})
                else:
                    raise AssertionError("duplicate source was accepted")
                if candidate.exists() or spy.query_calls:
                    raise AssertionError("duplicate source reached fixture publication or query driver")
            else:
                details.update(execute_case(ir, db, run_dir / case, spy))
                assert_oracle(cast(dict[str, object], details["actual"]), expected)
                if case == "BOUNDARY03":
                    count_details = execute_case(replace(ir, operator="count"), db, run_dir / (case + "-count"), spy)
                    assert_oracle(cast(dict[str, object], count_details["actual"]),
                                  {"rows": [[0]], "status": "empty", "missing_cells": 0})
                    details["count_empty_subcase"] = count_details
                if case == "BOUNDARY08":
                    if "ATTACH" in cast(list[dict[str, str]], details["queries"])[0]["sql"]:
                        raise AssertionError("special binding text was interpolated into SQL")
                if case == "BOUNDARY07":
                    actual = cast(dict[str, object], details["actual"])
                    diagnostic = cast(dict[str, object], actual["diagnostics"])
                    budget = cast(int, diagnostic["metadata_bytes"]) + sum(cast(list[int], diagnostic["row_bytes"])[:ir.limit])
                    driver_file = Path(cast(str, details["raw_report"]))
                    try:
                        materialize(ir, json_object(json_read(driver_file)), max_bytes=budget)
                    except Rejected as rejected:
                        if rejected.code != "resource_limit":
                            raise
                        details["sentinel_byte_subcase"] = {"error": rejected.code, "max_bytes": budget,
                                                            "observed_bytes": diagnostic["observed_bytes"], "result_published": False}
                    else:
                        raise AssertionError("sentinel bypassed byte budget")
            finish(case, details, spy)
        except Exception as error:
            finish(case, details, spy, error)
    expected_ids = {"query." + group + f"{i:02d}" for group, n in [("LEGAL", 12), ("DENY", 8), ("EXTERNAL", 8), ("TAMPER", 8), ("BOUNDARY", 8)] for i in range(1, n + 1)}
    ids = [cast(str, case["case_id"]) for case in cases]
    passed = sum(c["status"] == "PASS" for c in cases)
    verdict = len(cases) == 44 and set(ids) == expected_ids and len(ids) == len(set(ids)) and passed == 44
    positive_spy = DriverSpy()
    guarded_dispatch(approved.sql, approved.tree, scope, approved.tree.bindings, positive_spy, lambda: {"spy": "entered"})
    if positive_spy.launches != 1:
        raise AssertionError("execution-boundary spy is not wired")
    report: dict[str, object] = {
        "format_version": 1, "spike": "S2", "status": "PASS" if verdict else "BLOCKED_SQL",
        "hard_gate_verdict": verdict, "planned": 44, "executed": len(cases), "passed": passed,
        "case_ids": ids, "cases": cases, "run_dir": str(run_dir),
        "oracle_hash": digest(ORACLE),
        "versions": {"python": sys.version.split()[0], "duckdb": duckdb.__version__, "sqlglot": sqlglot.__version__},
        "node_whitelist": sorted(NODE_TYPES), "function_whitelist": sorted(FUNCTION_TYPES),
        "approved_objects": ["main.station_day"], "approved_columns": sorted(ALLOWED_COLUMNS),
        "parameter_rules": {"style": "anonymous positional ?", "order": ["time", "user_filter", "RLS"],
                            "values_in_sql": False, "strict_mapping": ["name", "kind", "value", "origin", "position"]},
        "capabilities": {"sum": "null-propagating CASE/COUNT/SUM", "count": "COUNT(*) including NULL rows",
                         "period_end": "exact endpoint, independent governed coverage, no fill-forward"},
        "spy_positive_control": {**asdict(positive_spy), "actual_database_calls": 0, "interception_wired": True},
        "limitations": ["Independent regression fixture for guarded query execution.",
                        "Only the three fixed operators, one approved table, AND user filters and fixed RLS are supported.",
                        "DuckDB configuration is a defense layer, not an OS sandbox.",
                        "Coverage authority is the manually confirmed A/B/C dimension domain; no fact-row inference.",
                        "No network, external files, extensions, or adversarial SQL were executed."],
    }
    json_write(run_dir / "report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", nargs=2, type=Path, required=True)
    args = parser.parse_args()
    worker(*args.worker)
