import { useEffect, useMemo, useRef, useState } from 'react';
import { init, use, type EChartsType } from 'echarts/core';
import { BarChart, LineChart, ScatterChart } from 'echarts/charts';
import { GridComponent, TooltipComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';
import type { ResultEnvelope, Widget } from '../api/types';
import { displayLabel, t, type Locale } from '../i18n/messages';
import { cell } from './rules';
import { chartOptions } from './chartOptions';

use([BarChart, LineChart, ScatterChart, TooltipComponent, GridComponent, SVGRenderer]);

export function ChartRenderer({ result, widget, locale }: { result: ResultEnvelope; widget: Widget; locale: Locale }) {
  const container = useRef<HTMLDivElement>(null), chart = useRef<EChartsType>(null);
  const options = useMemo(() => chartOptions(result, widget, locale), [result, widget, locale]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const node = container.current;
    if (!node) return;
    const measure = (width: number, height: number) => {
      if (!width || !height) return;
      if (chart.current) { chart.current.resize({ width, height }); return; }
      chart.current = init(node, undefined, { renderer: 'svg', width, height });
      setReady(true);
    };
    measure(node.clientWidth, node.clientHeight);
    const resize = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(entries => {
      const bounds = entries[0]?.contentRect;
      if (bounds) measure(bounds.width, bounds.height);
    });
    resize?.observe(node);
    return () => {
      resize?.disconnect();
      chart.current?.dispose();
      chart.current = null;
    };
  }, []);
  useEffect(() => { if (ready) chart.current?.setOption(options, { notMerge: true }); }, [options, ready]);
  const yIndex = result.columns.findIndex(c => c.field_id === widget.bindings.find(b => b.role === 'y')?.field_id);
  const y = result.columns[yIndex];
  const x = result.columns.find(c => c.field_id === widget.bindings.find(b => b.role === 'x')?.field_id);
  return <figure className="chart-figure">
    <figcaption>{displayLabel(locale, y?.label ?? '')}{y?.unit && ' · ' + displayLabel(locale, y.unit)}</figcaption>
    <div role="img" aria-label={displayLabel(locale, widget.title)}>
      <div className="chart" ref={container} aria-hidden="true"/>
    </div>
    <div className="chart-caption">
      <span>{displayLabel(locale, x?.label ?? '')}</span>
      {result.rows.some((_, i) => cell(result, i, yIndex).value === null) &&
        <span className="chart-gap"><i aria-hidden="true"/>{t(locale, 'missing')}</span>}
    </div>
  </figure>;
}
