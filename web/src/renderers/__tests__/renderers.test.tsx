import { test, expect } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { chartOptions } from '../chartOptions';
import { Renderer } from '..';
import { resolveResult, validateBindings, validateLayout, cell } from '../rules';
import { result, widget, view } from '../../api/__tests__/fixtures';
import type { Widget } from '../../api/types';
for (const type of ['number', 'table', 'bar', 'line'] as const) {
  test('workbench.UNIT.web_' + type + '_valid', () => {
    const r = result(type !== 'number'), w = widget(type); validateBindings(w, r);
    const html = renderToStaticMarkup(<Renderer widget={w} result={r} locale="en"/>);
    expect(html).toContain('renderer-' + type); expect(html).toContain('Parcels'); expect(html).toContain('items');
  });
  test('workbench.UNIT.web_' + type + '_invalid', () => {
    const w = widget(type); w.bindings[0].field_id = 'hidden'; expect(() => validateBindings(w, result(type !== 'number'))).toThrow('invalid_bindings');
  });
}
test('workbench.UNIT.web_unknown_renderer', () => {
  const w = { ...widget('number'), type: 'model_html' } as unknown as Widget;
  expect(renderToStaticMarkup(<Renderer widget={w} result={result()} locale="en"/>)).toContain('Unsupported');
});
test('workbench.UNIT.web_unknown_version', () => { const r = result(); r.pins.renderer_version = '99'; expect(() => validateBindings(widget('number'), r)).toThrow('unsupported_display'); });
test('workbench.UNIT.web_null_zero', () => {
  const r = result(); r.rows = [['0.00']]; expect(renderToStaticMarkup(<Renderer widget={widget('number')} result={r} locale="en"/>)).toContain('>0.00</strong>');
  r.rows = [[null]]; const html = renderToStaticMarkup(<Renderer widget={widget('number')} result={r} locale="en"/>); expect(html).toContain('Missing'); expect(html).not.toContain('>0.00</strong>');
});
test('workbench.UNIT.web_empty_count', () => {
  const r = result(); r.rows = [[0]]; r.columns[0].logical_type = 'integer'; r.completeness = { ...r.completeness, status: 'empty' };
  const html = renderToStaticMarkup(<Renderer widget={widget('number')} result={r} locale="zh-CN"/>); expect(html).toContain('>0</strong>'); expect(html).toContain('无数据');
});
test('workbench.UNIT.web_incomplete_scalar', () => {
  const r = result(); r.completeness = { ...r.completeness, status: 'incomplete', reason_code: 'null_input', missing_cells: 1 };
  const html = renderToStaticMarkup(<Renderer widget={widget('number')} result={r} locale="en"/>); expect(html).toContain('null_input'); expect(html).not.toContain('>38.00</strong>');
});
test('workbench.UNIT.web_truncated', () => { const r = result(true); r.completeness = { ...r.completeness, status: 'truncated', reason_code: 'row_limit' }; expect(renderToStaticMarkup(<Renderer widget={widget('table')} result={r} locale="en"/>)).toContain('row_limit'); expect(r.row_count).toBe(4); });
test('workbench.UNIT.web_chart_gaps', () => {
  const r = result(true), w = widget('line'), options = chartOptions(r, w, 'en');
  expect(options.animation).toBe(false);
  expect(options.series).toMatchObject([{ type: 'line', connectNulls: false, data: [11, 0, null, 14] },
    { type: 'scatter', data: [['2', 0]] }]);
  const html = renderToStaticMarkup(<Renderer widget={w} result={r} locale="en"/>);
  expect(html).toContain('role="img"');
  expect(html).toContain('>0.00</td>');
  expect(html).toContain('data-quality="missing"');
});
test('workbench.UNIT.web_empty_table', () => { const r = result(true); r.rows = []; r.row_count = 0; r.cell_quality = []; expect(renderToStaticMarkup(<Renderer widget={widget('table')} result={r} locale="en"/>)).toContain('No data'); });
test('workbench.UNIT.web_quality_hides_value', () => { const r = result(); r.cell_quality = [{ row_index: 0, field_id: 'value', status: 'incomplete' }]; expect(cell(r, 0, 0).value).toBeNull(); });
test('workbench.UNIT.web_line_order', () => { const r = result(true); [r.rows[0], r.rows[1]] = [r.rows[1], r.rows[0]]; expect(() => validateBindings(widget('line'), r)).toThrow('invalid_bindings'); });
test('workbench.UNIT.web_line_duplicate', () => { const r = result(true); r.rows[1][0] = r.rows[0][0]; expect(() => validateBindings(widget('line'), r)).toThrow('invalid_bindings'); });
test('workbench.UNIT.web_line_precision', () => { const r = result(true); r.columns[0].logical_type = 'datetime'; r.rows = [['2026-10-02T00:00:00.00000001Z', '1.00'], ['2026-10-02T00:00:00.00000002Z', '2.00']]; r.row_count = 2; r.cell_quality = []; validateBindings(widget('line'), r); });
test('workbench.UNIT.web_table_order', () => { const w = widget('table'); w.bindings.reverse(); expect(() => validateBindings(w, result(true))).toThrow(); });
test('workbench.UNIT.web_axis_role_order', () => { const w = widget('bar'); w.bindings.reverse(); const html = renderToStaticMarkup(<Renderer widget={w} result={result(true)} locale="en"/>); expect(html).toContain('2026-09-27'); expect(html).toContain('11.00'); });
test('workbench.UNIT.web_layout_edges', () => { validateLayout([{ x: 0, y: 0, w: 6, h: 2 }, { x: 6, y: 0, w: 6, h: 2 }]); });
test('workbench.UNIT.web_layout_overlap', () => { expect(() => validateLayout([{ x: 0, y: 0, w: 7, h: 2 }, { x: 6, y: 0, w: 6, h: 2 }])).toThrow(); });
test('workbench.UNIT.web_layout_overflow', () => { expect(() => validateLayout([{ x: 1, y: 0, w: 12, h: 2 }])).toThrow(); });
test('workbench.UNIT.web_refresh_binding', () => { const v = view(); expect(resolveResult(v, v.version.document_snapshot.widgets[0]).query_id).toBe('query_actual'); expect(v.version.document_snapshot.query_ids).toEqual(['query_anchor']); });
test('workbench.UNIT.web_binding_fingerprint', () => { const v = view(); v.results[0].authorization_fingerprint = 'other'; expect(() => resolveResult(v, v.version.document_snapshot.widgets[0])).toThrow('invalid_bindings'); });
test('workbench.UNIT.web_binding_no_fallback', () => { const v = view(); v.binding = null; expect(() => resolveResult(v, v.version.document_snapshot.widgets[0])).toThrow('stale_authorization'); });
test('workbench.UNIT.web_decimal_exact', () => {
  const r = result(); r.rows = [['9007199254740993.000001']]; expect(renderToStaticMarkup(<Renderer widget={widget('number')} result={r} locale="en"/>)).toContain('9007199254740993.000001');
  const chart = result(true); chart.rows[0][1] = '1' + '0'.repeat(310) + '.000001';
  const html = renderToStaticMarkup(<Renderer widget={widget('bar')} result={chart} locale="en"/>);
  expect(html).toContain(String(chart.rows[0][1])); expect(html).not.toContain('NaN'); expect(html).not.toContain('Infinity');
});
test('workbench.UNIT.web_text_escaped', () => { const w = widget('table'), r = result(true); r.rows[0][0] = '<script>run()</script>'; const html = renderToStaticMarkup(<Renderer widget={w} result={r} locale="en"/>); expect(html).toContain('&lt;script&gt;'); expect(html).not.toContain('<script>'); });

test('chart labels use the original decimal string and unit', () => {
  const r = result(true);
  r.rows[0][1] = '9007199254740993.000001';
  const options = chartOptions(r, widget('bar'), 'en');
  const series = (options.series as { label: { formatter: (p: { dataIndex: number }) => string } }[])[0];
  expect(series.label.formatter({ dataIndex: 0 })).toBe('9007199254740993.000001 items');
});
