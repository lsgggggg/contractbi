import type { ComposeOption } from 'echarts/core';
import type { BarSeriesOption, LineSeriesOption, ScatterSeriesOption, PieSeriesOption, HeatmapSeriesOption } from 'echarts/charts';
import type { GridComponentOption, TooltipComponentOption, LegendComponentOption, VisualMapComponentOption, DataZoomComponentOption } from 'echarts/components';
import type { ResultEnvelope, Widget } from '../api/types';
import { displayLabel, t, type Locale } from '../i18n/messages';
import { cell } from './rules';
import { exactPercentages, geometry, validateVariant, type ViewVariant } from './variants';

type Series = BarSeriesOption | LineSeriesOption | ScatterSeriesOption | PieSeriesOption | HeatmapSeriesOption;
export type ChartOptions = ComposeOption<Series | GridComponentOption | TooltipComponentOption |
  LegendComponentOption | VisualMapComponentOption | DataZoomComponentOption>;
const palette = { ink: '#242522', blue: '#536f80', slate: '#7c8276' };
const colors = ['#536f80', '#7c8276', '#916d57', '#677c79', '#89816f', '#747687'];
const paper = '#f8f8f5', grid = '#e4e6df', clay = '#916d57';
interface Point { row: number | null; label: string; raw: string | number | boolean | null; percent?: string }

export function chartOptions(result: ResultEnvelope, widget: Widget, locale: Locale,
  variant: ViewVariant = widget.type, explanationCodes: readonly string[] = []): ChartOptions {
  const p = validateVariant(result, widget, variant, explanationCodes);
  const column = result.columns[p.valueIndex], unit = displayLabel(locale, column.unit ?? '');
  const values = result.rows.map((_, i) => cell(result, i, p.valueIndex).value);
  const { coordinates, exponent } = geometry(values as (string | number | null)[]);
  const missing = t(locale, 'missing'), color = palette[widget.style.color_token];
  const mapping: Point[][] = [];
  const valueText = (point: Point) => point.row === null ? (locale === 'en' ? 'No returned record' : '无返回记录') :
    point.raw === null ? missing : [String(point.raw), unit].filter(Boolean).join(' ');
  const tooltipText = (item: { seriesIndex?: number; dataIndex?: number }) => {
    const point = mapping[item.seriesIndex ?? 0]?.[item.dataIndex ?? -1];
    return point ? point.label + ' · ' + valueText(point) + (point.percent ?
      ` · ${point.percent} (${locale === 'en' ? 'rounded to 2 decimals' : '四舍五入至两位小数'})` : '') : '';
  };
  const base: ChartOptions = {
    animation: false, backgroundColor: paper, color: colors, textStyle: { fontFamily: 'system-ui, sans-serif' },
    grid: { left: 12, right: 18, top: 28, bottom: 10, outerBoundsMode: 'auto' },
    tooltip: {
      trigger: 'axis', renderMode: 'html', confine: true, transitionDuration: 0,
      backgroundColor: paper, borderColor: grid, textStyle: { color: palette.ink },
      axisPointer: { type: 'line', lineStyle: { color: palette.slate, type: 'dashed' } },
      formatter: params => {
        const items = Array.isArray(params) ? params : [params];
        const node = document.createElement('div');
        node.style.whiteSpace = 'pre-line';
        node.textContent = [...new Set(items.map(tooltipText).filter(Boolean))].join('\n');
        return node;
      },
    },
  };
  const valueAxis = { type: 'value' as const, splitNumber: 4, splitLine: { lineStyle: { color: grid } },
    axisLabel: { color: '#555c51', fontSize: 10,
      formatter: (value: number) => (Math.abs(value) >= 1e8 ? value.toExponential(2) : String(value)) +
        (exponent ? ' × 10^' + exponent : '') } };
  const categoryAxis = (labels: string[], date = false) => ({
    type: 'category' as const, data: labels.map((_, i) => String(i)), boundaryGap: true,
    axisLine: { lineStyle: { color: grid } }, axisTick: { show: false },
    axisLabel: { color: '#555c51', hideOverlap: true, fontSize: 11,
      formatter: (index: string) => date && labels.length > 12 ? labels[Number(index)].slice(5) : labels[Number(index)] },
  });
  const zoom: DataZoomComponentOption[] = [
    { type: 'inside', xAxisIndex: 0, filterMode: 'none' },
    { type: 'slider', xAxisIndex: 0, filterMode: 'none', height: 16, bottom: 4 },
  ];
  const point = (row: number, label: string): Point => ({ row, label, raw: values[row] });
  if (variant === 'donut') {
    const percents = exactPercentages(values.map(String));
    mapping.push(p.rowIndices.map(i => ({ ...point(i, String(result.rows[i][p.categoryIndex])), percent: percents[i] })));
    return { ...base, tooltip: { ...base.tooltip, trigger: 'item' }, legend: { bottom: 0, type: 'scroll' },
      series: [{ type: 'pie', radius: ['48%', '74%'], center: ['50%', '44%'],
        data: p.rowIndices.map(i => ({ name: String(result.rows[i][p.categoryIndex]), value: coordinates[i]! })),
        label: { show: widget.style.show_labels, formatter: '{b}' }, labelLayout: { hideOverlap: true },
        emphasis: { scaleSize: 4, itemStyle: { shadowBlur: 6, shadowColor: '#00000018' } } }] };
  }
  if (variant === 'heatmap' || variant === 'multi_line') {
    const sites = new Map(p.sites.map((site, i) => [site, i]));
    const days = new Map(p.days.map((day, i) => [day, i]));
    if (variant === 'heatmap') {
      const valid: number[][] = [], gaps: number[][] = [], validPoints: Point[] = [], gapPoints: Point[] = [];
      result.rows.forEach((row, i) => {
        const site = String(row[p.siteIndex]), day = String(row[p.dayIndex]), xy = [days.get(day)!, sites.get(site)!];
        if (coordinates[i] === null) { gaps.push(xy); gapPoints.push(point(i, site + ' · ' + day)); }
        else { valid.push([...xy, coordinates[i]!]); validPoints.push(point(i, site + ' · ' + day)); }
      });
      mapping.push(validPoints, gapPoints);
      const numbers = valid.map(v => v[2]), min = numbers.length ? Math.min(...numbers) : 0,
        max = numbers.length ? Math.max(...numbers) : 1;
      return { ...base, grid: { left: 16, right: 16, top: 16, bottom: 62, outerBoundsMode: 'auto' },
        tooltip: { ...base.tooltip, trigger: 'item' },
        xAxis: categoryAxis(p.days, true), yAxis: categoryAxis(p.sites),
        visualMap: { type: 'continuous', min, max: max === min ? min + 1 : max, dimension: 2, seriesIndex: 0,
          orient: 'horizontal', left: 'center', bottom: 0, inRange: { color: ['#e5ebe9', '#536f80'] },
          formatter: v => String(v) + (exponent ? ' × 10^' + exponent : '') },
        series: [{ type: 'heatmap', data: valid, emphasis: { itemStyle: { borderColor: palette.ink, borderWidth: 1 } } },
          { type: 'scatter', name: missing, data: gaps, symbol: 'rect', symbolSize: [12, 12],
            itemStyle: { color: '#b7b8b1' }, label: { show: true, formatter: '×', color: '#454a43' } }] };
    }
    const series: Series[] = [];
    for (const [siteIndex, site] of p.sites.entries()) {
      const byDay = new Map(result.rows.flatMap((row, i) => String(row[p.siteIndex]) === site ? [[String(row[p.dayIndex]), i] as const] : []));
      const points = p.days.map(day => { const row = byDay.get(day); return row === undefined ?
        { row: null, label: site + ' · ' + day, raw: null } : point(row, site + ' · ' + day); });
      const data = p.days.map(day => { const row = byDay.get(day); return row === undefined ? null : coordinates[row]; });
      mapping.push(points);
      series.push({ type: 'line', name: site, data, connectNulls: false, symbol: 'circle', symbolSize: 5,
        lineStyle: { width: 2 }, emphasis: { focus: 'series' }, itemStyle: { color: colors[siteIndex % colors.length] } });
    }
    // Separate markers retain backend NULL versus absent-record provenance in tooltips.
    for (const [i, points] of [...mapping].entries()) {
      const gaps = points.flatMap((v, j) => v.raw === null ? [[String(j), 0]] : []);
      mapping.push(points.filter(v => v.raw === null));
      series.push({ type: 'scatter', name: p.sites[i] + ' · ' + missing, data: gaps,
        symbol: 'rect', symbolSize: [8, 3], itemStyle: { color: colors[i % colors.length] } });
    }
    return { ...base, grid: { left: 12, right: 18, top: 42, bottom: 42, outerBoundsMode: 'auto' },
      legend: { type: 'scroll', top: 0, data: p.sites }, dataZoom: zoom,
      xAxis: categoryAxis(p.days, true), yAxis: valueAxis, series };
  }
  const labels = p.rowIndices.map(i => String(result.rows[i][p.categoryIndex]));
  const points = p.rowIndices.map((i, j) => point(i, labels[j]));
  mapping.push(points);
  const horizontal = variant === 'hbar', line = variant === 'line' || variant === 'area';
  const series: Series[] = [{
    ...(line ? { type: 'line' as const, connectNulls: false, symbol: 'circle', symbolSize: 6,
      lineStyle: { width: 2 }, ...(variant === 'area' ? { areaStyle: { opacity: .13 } } : {}) } :
      { type: 'bar' as const, barMaxWidth: 54 }),
    name: displayLabel(locale, column.label), data: p.rowIndices.map(i => coordinates[i]), itemStyle: { color },
    emphasis: { focus: 'series', itemStyle: { color: '#3f5968' } },
    label: { show: widget.style.show_labels, position: horizontal ? 'right' : 'top', color, fontSize: 10,
      formatter: ({ dataIndex }) => labels.length <= 12 || dataIndex === 0 || dataIndex === labels.length - 1 ? valueText(points[dataIndex]) : '' },
    labelLayout: { hideOverlap: true },
  }];
  const gaps = points.flatMap((v, i) => v.raw === null ? [horizontal ? [0, String(i)] : [String(i), 0]] : []);
  if (gaps.length) {
    mapping.push(points.filter(v => v.raw === null));
    series.push({ type: 'scatter', data: gaps, name: missing, symbol: 'rect', symbolSize: [9, 3],
      itemStyle: { color: clay, opacity: 1 } });
  }
  return { ...base, ...(line ? { dataZoom: zoom, grid: { left: 26, right: 44, top: 28, bottom: 42, outerBoundsMode: 'auto' } } : {}),
    tooltip: { ...base.tooltip, axisPointer: { type: line ? 'line' : 'shadow' } },
    xAxis: horizontal ? valueAxis : categoryAxis(labels, result.columns[p.categoryIndex].logical_type === 'date'),
    yAxis: horizontal ? { ...categoryAxis(labels), inverse: true } : valueAxis, series };
}
