"""Renderer-neutral display instructions. All numbers retain their exact type."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from openbi.domain.contracts import (
    ColumnSpec, Completeness, DashboardReadView, Display, JsonScalar, Locale,
    ResultEnvelope, ServiceResult,
)
from openbi.domain.contracts.auxiliary import Ok, Err
from openbi.domain.contracts.roots import Widget
from .bindings import checked, validate_bindings, validate_read_view, failure


@dataclass(frozen=True)
class RenderedCell:
    raw_value: JsonScalar
    display_value: JsonScalar
    text: str
    quality: Literal['complete', 'missing', 'incomplete']
    state: str


@dataclass(frozen=True)
class RenderedWidget:
    widget_id: str
    document_query_id: str
    query_id: str
    result_id: str
    execution_id: str
    display: Display
    title: str
    locale: Locale
    columns: tuple[ColumnSpec, ...]
    rows: tuple[tuple[RenderedCell, ...], ...]
    completeness: Completeness
    message_key: str
    message: str
    connect_nulls: Literal[False] = False


_MESSAGES = {
    'complete': ('', ''),
    'empty': ('无匹配数据', 'No matching data'),
    'incomplete': ('数据缺测', 'Missing observations'),
    'truncated': ('结果已截断，仅显示已发布行', 'Truncated result; published rows only'),
    'coverage_unknown': ('覆盖范围未知', 'Coverage unknown'),
    'missing': ('缺测', 'Missing'),
}


def _message(state: str, locale: Locale) -> str:
    return _MESSAGES[state][0 if locale == 'zh-CN' else 1]


def render_widget(widget: Widget, result: ResultEnvelope,
                  locale: Locale) -> ServiceResult[RenderedWidget]:
    validation = validate_bindings(widget, result)
    if isinstance(validation, Err):
        return validation
    if locale not in ('zh-CN', 'en'):
        return failure('invalid_contract')
    widget, result = checked(widget), checked(result)
    # Chart roles determine axis order even when the binding array is reversed.
    fields = ([next(b.field_id for b in widget.bindings if b.role == role) for role in ('x', 'y')]
              if widget.type in ('bar', 'line') else [b.field_id for b in widget.bindings])
    indices = [[c.field_id for c in result.columns].index(f) for f in fields]
    quality = {(q.row_index, q.field_id): q.status for q in result.cell_quality}
    rendered = []
    for i, row in enumerate(result.rows):
        cells = []
        for field, index in zip(fields, indices):
            raw = row[index]
            q = quality.get((i, field), 'complete')
            state = 'complete'
            if widget.type == 'number' and result.completeness.status in ('incomplete', 'coverage_unknown', 'truncated'):
                state = result.completeness.status
            elif raw is None:
                state = result.completeness.status if result.completeness.status in ('empty', 'coverage_unknown') else 'missing'
            visible = raw if state == 'complete' else None
            text = (str(visible).lower() if isinstance(visible, bool) else str(visible)) if visible is not None else _message(state, locale)
            cells.append(RenderedCell(raw, visible, text, q, state))
        rendered.append(tuple(cells))
    state = result.completeness.status
    return Ok[RenderedWidget](kind='ok', value=RenderedWidget(
        widget.widget_id, widget.query_id, result.query_id, result.object_id, result.execution_id,
        widget.type, widget.title, locale, tuple(result.columns[i] for i in indices),
        tuple(rendered), result.completeness, 'presentation.' + state, _message(state, locale)))


def render_view(view: DashboardReadView) -> ServiceResult[list[RenderedWidget]]:
    validation = validate_read_view(view)
    if isinstance(validation, Err):
        return validation
    view = validation.value
    results = {r.object_id: r for r in view.results}
    entries = {e.widget_id: e for e in view.binding.entries}
    output = []
    for widget in view.version.document_snapshot.widgets:
        rendered = render_widget(widget, results[entries[widget.widget_id].result_id],
                                 view.version.document_snapshot.locale)
        if isinstance(rendered, Err):
            return rendered
        output.append(rendered.value)
    return Ok[list[RenderedWidget]](kind='ok', value=output)
