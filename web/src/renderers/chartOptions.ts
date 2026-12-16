import type { ComposeOption } from 'echarts/core';
import type { BarSeriesOption, LineSeriesOption, ScatterSeriesOption } from 'echarts/charts';
import type { GridComponentOption, TooltipComponentOption } from 'echarts/components';
import type { ResultEnvelope, Widget } from '../api/types';
import { displayLabel, t, type Locale } from '../i18n/messages';
import { cell } from './rules';

type ChartOptions = ComposeOption<BarSeriesOption | LineSeriesOption | ScatterSeriesOption |
  GridComponentOption | TooltipComponentOption>;

const palette = { ink: '#242522', blue: '#536f80', slate: '#7c8276' };
const paper = '#f8f8f5', grid = '#e4e6df', clay = '#916d57';

export function chartOptions(result: ResultEnvelope, widget: Widget, locale: Locale): ChartOptions {
  const x = result.columns.findIndex(c => c.field_id === widget.bindings.find(b => b.role === 'x')?.field_id);
  const y = result.columns.findIndex(c => c.field_id === widget.bindings.find(b => b.role === 'y')?.field_id);
  const column = result.columns[y], unit = displayLabel(locale, column.unit ?? '');
  const labels = result.rows.map(row => String(row[x]));
  const values = result.rows.map((_, i) => cell(result, i, y).value);
  const missing = t(locale, 'missing');
  // Use a common exponent only for geometry beyond the safe range of the value axis.
  const digits = values.reduce<number>((max, v) => Math.max(max,
    String(v ?? '').replace(/^-/, '').split('.')[0].length), 0);
  const exponent = digits > 250 ? digits - 1 : 0;
  const coordinates = values.map(value => {
    if (value === null) return null;
    if (!exponent) return Number(value);
    const [whole, fraction = ''] = String(value).split('.');
    const negative = whole.startsWith('-'), magnitude = whole.replace(/^-/, '');
    return Number((negative ? '-' : '') + magnitude[0] + '.' +
      (magnitude.slice(1) + fraction).slice(0, 16) + 'e' + (magnitude.length - 1 - exponent));
  });
  const valueText = (i: number) => values[i] == null ? missing : [String(values[i]), unit].filter(Boolean).join(' ');
  const color = palette[widget.style.color_token], dense = labels.length > 12;
  const display = widget.type === 'line'
    ? { type: 'line' as const, connectNulls: false, symbol: 'circle', symbolSize: 6, lineStyle: { width: 2 } }
    : { type: 'bar' as const, barMaxWidth: 54 };
  const series: BarSeriesOption | LineSeriesOption = {
    ...display, name: displayLabel(locale, column.label), data: coordinates,
    itemStyle: { color }, emphasis: { disabled: true },
    label: { show: widget.style.show_labels, position: 'top', color, fontSize: 10,
      formatter: ({ dataIndex }) => !dense || dataIndex === 0 || dataIndex === labels.length - 1 ? valueText(dataIndex) : '' },
    labelLayout: { hideOverlap: true },
  };
  const gaps = values.flatMap((v, i) => v === null ? [[String(i), 0]] : []);
  return {
    animation: false, backgroundColor: paper, textStyle: { fontFamily: 'system-ui, sans-serif' },
    grid: { left: 12, right: 18, top: 28, bottom: 10, outerBoundsMode: 'auto' },
    xAxis: {
      type: 'category', data: labels.map((_, i) => String(i)), boundaryGap: true,
      axisLine: { lineStyle: { color: grid } }, axisTick: { show: false },
      axisLabel: { color: '#555c51', hideOverlap: true, fontSize: 11, formatter: index => {
        const label = labels[Number(index)];
        return result.columns[x].logical_type === 'date' && dense ? label.slice(5) : label;
      } },
    },
    yAxis: { type: 'value', splitNumber: 4, splitLine: { lineStyle: { color: grid } },
      axisLabel: { color: '#555c51', fontSize: 10,
        formatter: (value: number) => (Math.abs(value) >= 1e8 ? value.toExponential(2) : String(value))
          + (exponent ? ' × 10^' + exponent : '') } },
    tooltip: {
      trigger: 'axis', renderMode: 'html', confine: true, transitionDuration: 0,
      backgroundColor: paper, borderColor: grid, textStyle: { color: palette.ink },
      axisPointer: { type: 'line', lineStyle: { color: palette.slate, type: 'dashed' } },
      formatter: params => {
        const item = Array.isArray(params) ? params[0] : params;
        const index = Number(item?.name);
        const tooltip = document.createElement('div');
        if (Number.isInteger(index) && index >= 0 && index < labels.length) {
          tooltip.textContent = labels[index] + ' · ' + valueText(index);
        }
        return tooltip;
      },
    },
    series: gaps.length ? [series, {
      type: 'scatter', data: gaps, name: missing, symbol: 'rect', symbolSize: [9, 3],
      itemStyle: { color: clay, opacity: 1 }, emphasis: { disabled: true },
    }] : [series],
  };
}
