"""Pure presentation ABI and explicit authorized read-view resolution."""
from __future__ import annotations

import hashlib
from typing import cast

from pydantic import BaseModel, ValidationError

from openbi.domain.contracts import (
    DashboardDocument, DashboardReadView, Display, FactSet, GovernedPlan, PresentationSpec,
    ResultEnvelope, ServiceResult,
)
from openbi.domain.contracts.auxiliary import Ok, Err
from openbi.domain.contracts.common import ErrorCode, ErrorInfo, SafeContext, Provenance
from openbi.domain.contracts.roots import Binding, Widget, Style
from openbi.domain.hashing import JSONValue, canonical_json, content_hash
from openbi.domain.semantics import (
    ContractViolation, demand, validate_result, validate_facts, validate_document,
    instant_order_key,
)
from openbi.domain.versions import RENDERER_VERSION
from .layout import default_grid, validate_layout


def failure(code: ErrorCode) -> Err:
    return Err(kind='error', error=ErrorInfo(
        code=code, retryable=False, message_key='presentation.' + code,
        safe_context=SafeContext(stage='presentation')))


def checked[T: BaseModel](value: T) -> T:
    """Revalidate and detach mutable nested lists of a frozen contract instance."""
    return type(value).model_validate(value.model_dump(mode='json', warnings='none'))


def json_value(value: BaseModel) -> dict[str, JSONValue]:
    # This is serialization of the authoritative DTO, never a substitute type.
    return cast(dict[str, JSONValue], value.model_dump(mode='json'))


def _check_result(result: ResultEnvelope) -> None:
    demand(result.pins.renderer_version == RENDERER_VERSION,
           'renderer version', 'unsupported_display')
    validate_result(json_value(result))


def _check_facts(facts: FactSet, result: ResultEnvelope) -> None:
    demand(facts.workspace_id == result.workspace_id, 'facts workspace', 'invalid_bindings')
    validate_facts(json_value(facts), json_value(result))


def _matrix(widget: Widget, result: ResultEnvelope) -> None:
    """Shared four-renderer matrix, with exact datetime fractional ordering."""
    pairs = [(b.role, b.field_id) for b in widget.bindings]
    columns = {c.field_id: c for c in result.columns}
    demand(len(pairs) == len(set(pairs)) and all(f in columns for _, f in pairs),
           'binding references', 'invalid_bindings')
    if widget.type == 'number':
        demand(pairs == [('value', 'value')] and len(result.rows) == 1
               and columns['value'].logical_type in ('integer', 'decimal'),
               'number matrix', 'invalid_bindings')
    elif widget.type == 'table':
        demand(pairs == [('detail', c.field_id) for c in result.columns],
               'table matrix', 'invalid_bindings')
    else:
        roles = {role: field for role, field in pairs}
        demand(len(pairs) == 2 and set(roles) == {'x', 'y'} and roles['y'] == 'value',
               'chart matrix', 'invalid_bindings')
        demand(columns['value'].logical_type in ('integer', 'decimal'),
               'numeric y', 'invalid_bindings')
        x = roles['x']
        allowed = ('string', 'date') if widget.type == 'bar' else ('date', 'datetime')
        demand(columns[x].logical_type in allowed, 'x type', 'invalid_bindings')
        coordinates = [row[[c.field_id for c in result.columns].index(x)] for row in result.rows]
        demand(all(v is not None for v in coordinates), 'nonnull chart x', 'invalid_bindings')
        if widget.type == 'line':
            keys = [instant_order_key(cast(str, v)) for v in coordinates] if columns[x].logical_type == 'datetime' else coordinates
            demand(all(a < b for a, b in zip(keys, keys[1:])),
                   'line strictly increasing', 'invalid_bindings')


def validate_bindings(widget: Widget, result: ResultEnvelope) -> ServiceResult[bool]:
    """The caller resolves the document anchor before calling this function."""
    try:
        widget, result = checked(widget), checked(result)
        _check_result(result)
        _matrix(widget, result)
        return Ok[bool](kind='ok', value=True)
    except ContractViolation as exc:
        return failure(cast(ErrorCode, exc.code))
    except (ValidationError, ValueError, TypeError, AttributeError, KeyError):
        return failure('invalid_bindings')


def automatic_bindings(display: Display, result: ResultEnvelope) -> list[Binding]:
    if display == 'table':
        return [Binding(role='detail', field_id=c.field_id) for c in result.columns]
    if display == 'number':
        return [Binding(role='value', field_id='value')]
    dimensions = [c for c in result.columns if c.field_id != 'value']
    demand(len(dimensions) == 1, 'unambiguous chart axis', 'unsupported_display')
    return [Binding(role='x', field_id=dimensions[0].field_id), Binding(role='y', field_id='value')]


def present(plan: GovernedPlan, results: list[ResultEnvelope], facts: list[FactSet],
            spec: PresentationSpec) -> ServiceResult[DashboardDocument]:
    """N01 ABI. Deterministic output from explicit inputs; no state/store access."""
    try:
        plan, spec = checked(plan), checked(spec)
        demand(len(plan.query_ids) == 1 and len(set(plan.query_ids)) == 1,
               'first phase one query', 'unsupported_query_shape')
        demand(len(results) == len(facts) == 1, 'exact result/fact set', 'invalid_bindings')
        result, fact_set = checked(results[0]), checked(facts[0])
        _check_result(result)
        demand(result.query_id == plan.query_ids[0] and result.workspace_id == plan.workspace_id
               and result.pins == plan.pins, 'plan result pins/scope', 'invalid_bindings')
        _check_facts(fact_set, result)
        label = next((c.label for c in result.columns if c.field_id == 'value'), result.columns[0].label)
        title = spec.title if spec.title is not None else (
            ('指标结果：' if spec.locale == 'zh-CN' else 'Result: ') + label)[:120]
        identity = hashlib.sha256(canonical_json([plan.object_id, json_value(spec)])).hexdigest()[:48]
        widget = Widget(widget_id='widget_' + identity, type=spec.display, title=title,
                        query_id=plan.query_ids[0], bindings=automatic_bindings(spec.display, result),
                        grid=default_grid(spec.display), style=Style(color_token='ink', show_labels=True))
        try:
            _matrix(widget, result)
        except ContractViolation:
            return failure('unsupported_display')
        document = DashboardDocument(
            schema_version='openbi/dashboard_document/v1', object_id='dash_' + identity,
            workspace_id=plan.workspace_id,
            provenance=Provenance(origin='derived', producer='openbi.presentation',
                                  parents=[plan.object_id, result.object_id, fact_set.object_id]),
            title=title, catalog_release_id=plan.pins.catalog_release_id,
            renderer_version=RENDERER_VERSION, query_ids=list(plan.query_ids),
            widgets=[widget], locale=spec.locale)
        validate_document(json_value(document), json_value(result))
        return Ok[DashboardDocument](kind='ok', value=document)
    except ContractViolation as exc:
        return failure(cast(ErrorCode, exc.code))
    except (ValidationError, ValueError, TypeError, AttributeError, KeyError):
        return failure('invalid_contract')


def validate_read_view(view: DashboardReadView) -> ServiceResult[DashboardReadView]:
    """Validate only storage's current-ACL snapshot; never find another/latest run."""
    try:
        view = checked(view)
        if view.refresh.state == 'denied':
            return failure('access_denied')
        if view.refresh.state == 'stale':
            return failure('stale_authorization')
        if view.binding is None:
            return failure('not_ready' if view.refresh.state == 'never_run' else 'stale_authorization')
        version, binding = view.version, view.binding
        document = version.document_snapshot
        demand(document.renderer_version == RENDERER_VERSION, 'renderer', 'unsupported_display')
        demand(version.workspace_id == document.workspace_id == binding.workspace_id
               and version.dashboard_id == document.object_id == binding.dashboard_id
               and version.object_id == binding.version_id
               and view.binding_revision == binding.revision
               and binding.revision == binding.base_binding_revision + 1,
               'view binding identity', 'invalid_bindings')
        demand(content_hash('document_version', json_value(version)) == version.content_hash,
               'version hash', 'invalid_bindings')
        validate_document(json_value(document), None)
        layout = validate_layout(document.widgets)
        if isinstance(layout, Err):
            return layout
        entries = {e.widget_id: e for e in binding.entries}
        demand(len(entries) == len(binding.entries)
               and set(entries) == {w.widget_id for w in document.widgets},
               'exact widget mapping', 'invalid_bindings')
        for records, ids in ((view.results, {e.result_id for e in binding.entries}),
                             (view.facts, {e.fact_set_id for e in binding.entries}),
                             (view.evidence, {e.evidence_id for e in binding.entries})):
            demand(len({r.object_id for r in records}) == len(records)
                   and {r.object_id for r in records} == ids
                   and all(r.workspace_id == version.workspace_id for r in records),
                   'exact authorized view membership', 'invalid_bindings')
        results = {r.object_id: r for r in view.results}
        facts = {f.object_id: f for f in view.facts}
        evidence = {e.object_id: e for e in view.evidence}
        for widget in document.widgets:
            entry = entries[widget.widget_id]
            result, fact, ev = results[entry.result_id], facts[entry.fact_set_id], evidence[entry.evidence_id]
            demand(entry.document_query_id == widget.query_id
                   and entry.query_id == result.query_id == ev.query_id
                   and entry.execution_id == result.execution_id
                   and entry.plan_id == ev.plan_id
                   and entry.pins == result.pins == ev.pins
                   and entry.data_revision == result.data_revision,
                   'anchor to actual run', 'invalid_bindings')
            demand(result.authorization_fingerprint == binding.authorization_fingerprint,
                   'binding authorization', 'stale_authorization')
            _check_result(result)
            _check_facts(fact, result)
            _matrix(widget, result)
        return Ok[DashboardReadView](kind='ok', value=view)
    except ContractViolation as exc:
        return failure(cast(ErrorCode, exc.code))
    except (ValidationError, ValueError, TypeError, AttributeError, KeyError):
        return failure('invalid_bindings')


def resolve_widget_result(view: DashboardReadView, widget_id: str) -> ServiceResult[ResultEnvelope]:
    valid = validate_read_view(view)
    if isinstance(valid, Err):
        return valid
    entry = next((e for e in valid.value.binding.entries if e.widget_id == widget_id), None)
    if entry is None:
        return failure('invalid_bindings')
    result = next(r for r in valid.value.results if r.object_id == entry.result_id)
    return Ok[ResultEnvelope](kind='ok', value=checked(result))
