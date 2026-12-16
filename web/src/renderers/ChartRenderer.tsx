import { useEffect, useMemo, useRef, useState } from 'react';
import { init, use, type EChartsType } from 'echarts/core';
import { BarChart, LineChart, ScatterChart, PieChart, HeatmapChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, LegendComponent, VisualMapComponent, DataZoomComponent } from 'echarts/components';
import { LabelLayout } from 'echarts/features';
import { SVGRenderer } from 'echarts/renderers';
import type { ResultEnvelope, Widget } from '../api/types';
import { displayLabel, t, type Locale } from '../i18n/messages';
import { cell } from './rules';
import { chartOptions } from './chartOptions';
import type { ViewVariant } from './variants';

use([BarChart, LineChart, ScatterChart, PieChart, HeatmapChart, TooltipComponent, GridComponent,
  LegendComponent, VisualMapComponent, DataZoomComponent, LabelLayout, SVGRenderer]);

export interface ChartRendererProps {
  result: ResultEnvelope;
  widget: Widget;
  locale: Locale;
  variant?: ViewVariant;
  explanationCodes?: readonly string[];
  onInstance?: (instance: EChartsType | null) => void;
}
export function ChartRenderer({ result, widget, locale, variant = widget.type, explanationCodes,
  onInstance }: ChartRendererProps) {
  const container = useRef<HTMLDivElement>(null), chart = useRef<EChartsType>(null);
  const listener = useRef(onInstance);
  listener.current = onInstance;
  const evidenceKey = (explanationCodes ?? []).join('\0');
  const options = useMemo(() => chartOptions(result, widget, locale, variant, explanationCodes),
    [result, widget, locale, variant, evidenceKey]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const node = container.current;
    if (!node) return;
    let frame = 0;
    const measure = () => {
      frame = 0;
      const width = node.clientWidth, height = node.clientHeight;
      if (!width || !height) return;
      if (chart.current) { chart.current.resize({ width, height }); return; }
      chart.current = init(node, undefined, { renderer: 'svg', width, height });
      listener.current?.(chart.current);
      setReady(true);
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(measure); };
    measure();
    const resize = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(schedule);
    resize?.observe(node);
    return () => {
      resize?.disconnect();
      if (frame) cancelAnimationFrame(frame);
      listener.current?.(null);
      chart.current?.dispose();
      chart.current = null;
    };
  }, []);
  useEffect(() => { if (ready) chart.current?.setOption(options, { notMerge: true }); }, [options, ready]);
  const yIndex = result.columns.findIndex(c => c.field_id === 'value'), y = result.columns[yIndex];
  const dimensions = result.columns.filter(c => c.field_id !== 'value');
  return <figure className="chart-figure">
    <figcaption>{displayLabel(locale, y?.label ?? '')}{y?.unit && ' · ' + displayLabel(locale, y.unit)}</figcaption>
    <div role="img" aria-label={displayLabel(locale, widget.title)}>
      <div className="chart" ref={container} aria-hidden="true"/>
    </div>
    <div className="chart-caption">
      <span>{dimensions.map(c => displayLabel(locale, c.label)).join(' × ')}</span>
      {result.rows.some((_, i) => cell(result, i, yIndex).value === null) &&
        <span className="chart-gap"><i aria-hidden="true"/>{t(locale, 'missing')}</span>}
    </div>
  </figure>;
}
