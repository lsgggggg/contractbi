import { test, expect, vi, afterEach } from 'vitest';
import { init } from 'echarts/core';
import { renderToStaticMarkup } from 'react-dom/server';
import type { ResultEnvelope, Widget } from '../../api/types';
import { evidence, result, widget, view } from '../../api/__tests__/fixtures';
import { availableVariants, compareDecimal, exactPercentages, geometry, validateVariant } from '../variants';
import { chartOptions } from '../chartOptions';
import { Renderer } from '..';
import { resolveEvidence } from '../rules';

const flow = ['sum_confirmed_flow'];
afterEach(() => vi.unstubAllGlobals());
function categories(values: (string | null)[] = ['2.00', '3.00']) {
  const r = result(true), w = widget('bar');
  r.columns[0].logical_type = 'string';
  r.rows = values.map((v, i) => ['site-' + i, v]); r.row_count = r.rows.length; r.cell_quality = [];
  return { r, w };
}
function matrix(): { r: ResultEnvelope; w: Widget } {
  const r = result(true);
  r.columns = [{ ...r.columns[0], field_id: 'site', logical_type: 'string' },
    { ...r.columns[0], field_id: 'day', logical_type: 'date' }, r.columns[1]];
  r.rows = [['North-B', '2026-09-02', '9007199254740993.000001'], ['North-A', '2026-09-01', '0.00'],
    ['North-B', '2026-09-01', null]];
  r.row_count = 3; r.cell_quality = [];
  const w = widget('table'); w.bindings = r.columns.map(c => ({ role: 'detail', field_id: c.field_id }));
  return { r, w };
}
function tip(options: ReturnType<typeof chartOptions>, seriesIndex: number, dataIndex: number) {
  vi.stubGlobal('document', { createElement: () => ({ style: {}, textContent: '' }) });
  const formatter = (options.tooltip as { formatter: (p: unknown) => HTMLElement }).formatter;
  return formatter({ seriesIndex, dataIndex }).textContent;
}
for (const [a, b, sign] of [
  ['9007199254740993.000001', '9007199254740993.000000', 1],
  ['-9007199254740993.000001', '-9007199254740993.000000', -1],
  ['0.000000000000000000001', '0.000000000000000000002', -1],
  ['1.000', '1', 0], ['-0.00', '0', 0], ['9.999', '10', -1], ['-2', '-10', 1],
] as const) test(`exact decimal order ${a} / ${b}`, () => expect(Math.sign(compareDecimal(a, b)) || 0).toBe(sign));

test('horizontal rank is stable and labels/tooltips map back to original rows', () => {
  const { r, w } = categories(['9007199254740993.000000', '9007199254740993.000001', null, '9007199254740993.000001']);
  const original = structuredClone(r);
  expect(validateVariant(r, w, 'hbar').rowIndices).toEqual([1, 3, 0, 2]);
  const options = chartOptions(r, w, 'en', 'hbar');
  expect(tip(options, 0, 0)).toBe('site-1 · 9007199254740993.000001 items');
  expect(tip(options, 0, 2)).toBe('site-0 · 9007199254740993.000000 items');
  expect(tip(options, 1, 0)).toBe('site-2 · Missing');
  expect(r).toEqual(original);
});
test('bar hover and axis pointer remain enabled', () => {
  const { r, w } = categories(); const options = chartOptions(r, w, 'en');
  expect(options.series).toMatchObject([{ emphasis: { focus: 'series' } }]);
  expect(options.tooltip).toMatchObject({ axisPointer: { type: 'shadow' } });
});
for (const codes of [[], ['exact_period_end'], ['count_rows'], ['sum'], [...flow, 'exact_period_end'], [...flow, 'count_rows']])
  test('donut rejects unknown or nonadditive evidence ' + codes, () => {
    const { r, w } = categories(); expect(() => validateVariant(r, w, 'donut', codes)).toThrow('unsupported_display');
  });
for (const status of ['incomplete', 'coverage_unknown', 'truncated', 'empty'] as const)
  test('donut rejects completeness ' + status, () => {
    const { r, w } = categories(); r.completeness.status = status;
    expect(availableVariants(r, w, flow)).not.toContain('donut');
  });
for (const values of [[null, '2'], ['-0.01', '2'], ['0', '0'], []])
  test('donut rejects missing, negative, zero total or no rows ' + values, () => {
    const { r, w } = categories(values); expect(() => validateVariant(r, w, 'donut', flow)).toThrow();
  });
test('donut rejects a quality-masked numeric cell and contradictory missing count', () => {
  const { r, w } = categories(); r.cell_quality = [{ row_index: 0, field_id: 'value', status: 'incomplete' }];
  expect(() => validateVariant(r, w, 'donut', flow)).toThrow();
  r.cell_quality = []; r.completeness.missing_cells = 1;
  expect(() => validateVariant(r, w, 'donut', flow)).toThrow();
});
test('donut exact percentages explicitly state rounding and preserve original value', () => {
  const { r, w } = categories(['9007199254740993.000001', '18014398509481986.000002']);
  expect(exactPercentages(r.rows.map(row => String(row[1])))).toEqual(['33.33%', '66.67%']);
  const options = chartOptions(r, w, 'en', 'donut', flow);
  expect(tip(options, 0, 0)).toBe('site-0 · 9007199254740993.000001 items · 33.33% (rounded to 2 decimals)');
  expect(exactPercentages(['1', '31'])).toEqual(['3.13%', '96.88%']);
});
for (const variant of ['line', 'area'] as const) test(variant + ' keeps null, zero, explicit missing markers and zoom', () => {
  const r = result(true), options = chartOptions(r, widget('line'), 'en', variant);
  expect(options.series).toMatchObject([{ type: 'line', connectNulls: false, data: [11, 0, null, 14] },
    { type: 'scatter', data: [['2', 0]] }]);
  expect(options.dataZoom).toMatchObject([{ type: 'inside', filterMode: 'none' }, { type: 'slider' }]);
  expect(tip(options, 0, 2)).toContain('Missing');
});
test('heatmap splits NULL from values and only exposes sites in authorized results', () => {
  const { r, w } = matrix(), options = chartOptions(r, w, 'en', 'heatmap');
  expect(validateVariant(r, w, 'heatmap').sites).toEqual(['North-A', 'North-B']);
  expect(options.series).toMatchObject([{ type: 'heatmap', data: [[1, 1, expect.any(Number)], [0, 0, 0]] },
    { type: 'scatter', data: [[0, 1]] }]);
  expect(options.visualMap).toMatchObject({ seriesIndex: 0, dimension: 2 });
  expect(tip(options, 1, 0)).toBe('North-B · 2026-09-01 · Missing');
  expect(tip(options, 0, 0)).toContain('9007199254740993.000001');
});
for (const variant of ['heatmap', 'multi_line'] as const) test(variant + ' rejects duplicate coordinate and malformed dates', () => {
  const { r, w } = matrix(); r.rows.push([...r.rows[0]]); r.row_count++;
  expect(() => validateVariant(r, w, variant)).toThrow('invalid_bindings');
  r.rows.pop(); r.row_count--; r.rows[0][1] = '2026-02-30';
  expect(() => validateVariant(r, w, variant)).toThrow('invalid_bindings');
});
test('multi line sorts days, retains NULL gaps and distinguishes absent returned records', () => {
  const { r, w } = matrix(), options = chartOptions(r, w, 'en', 'multi_line');
  expect(options.series).toMatchObject([
    { name: 'North-A', type: 'line', data: [0, null], connectNulls: false },
    { name: 'North-B', type: 'line', data: [null, expect.any(Number)], connectNulls: false },
    { type: 'scatter', data: [['1', 0]] },
    { type: 'scatter', data: [['0', 0]] },
  ]);
  expect(tip(options, 0, 1)).toContain('No returned record');
  expect(tip(options, 1, 0)).toContain('Missing');
  expect(tip(options, 1, 1)).toContain('9007199254740993.000001');
  expect(r.rows[0][1]).toBe('2026-09-02');
});
test('hostile text stays textContent in tooltip and escaped in exact table', () => {
  const { r, w } = categories(); r.rows[0][0] = '<img src=x onerror=alert(1)>';
  expect(tip(chartOptions(r, w, 'en'), 0, 0)).toContain('<img src=x');
  expect(renderToStaticMarkup(<Renderer result={r} widget={w} locale="en" variant="table"/>)).toContain('&lt;img');
});
for (const status of ['incomplete', 'coverage_unknown', 'truncated'] as const)
  for (const variant of ['number', 'kpi'] as const) test(variant + ' hides scalar with ' + status, () => {
    const r = result(); r.completeness.status = status;
    const html = renderToStaticMarkup(<Renderer result={r} widget={widget('number')} locale="en" variant={variant}/>);
    expect(html).not.toContain('>38.00</strong>'); expect(html).toContain('>—</strong>');
  });
test('period-end coverage shows observed/expected and authorized missing names, not stock sum', () => {
  const { r, w } = categories(['10000.00', null]);
  r.completeness = { status: 'incomplete', expected_entities: 2, observed_entities: 1, missing_cells: 1, reason_code: 'null_input' };
  const html = renderToStaticMarkup(<Renderer result={r} widget={w} locale="en" variant="coverage_kpi" explanationCodes={['exact_period_end']}/>);
  expect(html).toContain('>1 / 2</strong>'); expect(html).toContain('site-1'); expect(html).not.toContain('10000');
  expect(() => validateVariant(r, w, 'coverage_kpi', flow)).toThrow('unsupported_display');
  r.completeness.status = 'truncated';
  expect(renderToStaticMarkup(<Renderer result={r} widget={w} locale="en" variant="coverage_kpi" explanationCodes={['exact_period_end']}/>)).not.toContain('>1 / 2</strong>');
});
test('geometry rescales huge and tiny values without rewriting exact strings', () => {
  const big = '1' + '0'.repeat(310), small = '0.' + '0'.repeat(310) + '1';
  expect(geometry([big, '0', null])).toEqual({ exponent: 310, coordinates: [1, 0, null] });
  expect(geometry([small])).toEqual({ exponent: -311, coordinates: [1] });
  expect(() => geometry([big, small])).toThrow('unsupported_display');
});
test('variant cannot turn a dimensional table into a scalar or arbitrary graph', () => {
  const { r, w } = matrix(); expect(() => validateVariant(r, w, 'kpi')).toThrow('unsupported_display');
  expect(() => validateVariant(r, w, 'donut', flow)).toThrow('unsupported_display');
  expect(availableVariants(r, w, flow)).toEqual(['heatmap', 'multi_line', 'table']);
});

test('unsafe dynamic range falls back to the exact table without a render crash', () => {
  const { r, w } = categories(['1' + '0'.repeat(310), '0.' + '0'.repeat(310) + '1']);
  const html = renderToStaticMarkup(<Renderer result={r} widget={w} locale="en"/>);
  expect(html).toContain('renderer-table'); expect(html).toContain(String(r.rows[1][1]));
});

for (const variant of ['bar', 'hbar', 'donut', 'line', 'area', 'heatmap', 'multi_line'] as const)
  test('registered SVG renderer renders ' + variant + ' options with ECharts', () => {
    const { r, w } = variant === 'heatmap' || variant === 'multi_line' ? matrix() :
      variant === 'line' || variant === 'area' ? { r: result(true), w: widget('line') } : categories();
    const chart = init(null, undefined, { renderer: 'svg', ssr: true, width: 800, height: 400 });
    try {
      chart.setOption(chartOptions(r, w, 'en', variant, flow));
      const svg = chart.renderToSVGString();
      expect(svg).toContain('<svg'); expect(svg).not.toContain('NaN'); expect(svg).not.toContain('Infinity');
    } finally { chart.dispose(); }
  });

test('evidence is resolved from the current run binding and mismatched evidence is rejected', () => {
  const v = view(); expect(resolveEvidence(v, v.version.document_snapshot.widgets[0]).object_id).toBe('evidence1');
  const { r, w } = categories();
  const html = renderToStaticMarkup(<Renderer result={r} widget={w} locale="en" variant="donut"
    evidence={{ ...evidence, query_id: 'other_query', explanation_codes: flow }}/>);
  expect(html).toContain('role="alert"'); expect(html).not.toContain('renderer-donut');
});
