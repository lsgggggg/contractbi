import { useRef, useState } from 'react';
import type { EChartsType } from 'echarts/core';
import type { ResultEnvelope, Widget } from '../../api/types';
import { exportSvg, exportPng, type ViewVariant } from '../../renderers';
import type { ExportableChart } from '../../renderers/exportChart';
import { cell, scalarIsUntrusted } from '../../renderers/rules';
import { displayLabel, formatExactDecimal, t, type Locale } from '../../i18n/messages';
const escape = (v: string) => v.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
/** Scalar and exact-table exports preserve the same quality masking as the on-screen view. */
export function textExport(result: ResultEnvelope, widget: Widget, variant: ViewVariant, locale: Locale): ExportableChart {
  const q = result.completeness;
  const rows = variant === 'coverage_kpi' ? [q.status === 'truncated' || q.status === 'coverage_unknown' ? '—' : `${q.observed_entities ?? '—'} / ${q.expected_entities ?? '—'}`] :
    variant === 'number' || variant === 'kpi' ? [scalarIsUntrusted(result) ? '—' : (variant === 'kpi' ? formatExactDecimal(String(cell(result, 0, 0).value ?? '—')) : String(cell(result, 0, 0).value ?? '—'))] :
      [result.columns.map(c => displayLabel(locale, c.label)).join('  |  '), ...result.rows.map((row, i) => row.map((_, j) => String(cell(result, i, j).value ?? '—')).join('  |  '))];
  const lines = [displayLabel(locale, widget.title), t(locale, q.status), ...rows], height = 80 + lines.length * 25;
  return { getWidth: () => 1100, getHeight: () => height, renderToSVGString: () =>
    `<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="${height}"><rect width="100%" height="100%" fill="#f8f8f5"/>` +
    lines.map((s, i) => `<text x="24" y="${36 + i * 25}" fill="#242522" font-size="16">${escape(s)}</text>`).join('') + '</svg>' };
}
export function useCardExport(result: ResultEnvelope, widget: Widget, variant: ViewVariant, locale: Locale) {
  const instance = useRef<EChartsType | null>(null), [failed, setFailed] = useState(false), [pending, setPending] = useState(false);
  const onInstance = (chart: EChartsType | null) => { instance.current = chart; };
  async function download(format: 'svg' | 'png') {
    setFailed(false); setPending(true);
    try {
      const chart = instance.current ?? textExport(result, widget, variant, locale);
      if (format === 'svg') exportSvg(chart, 'chart'); else await exportPng(chart, 'chart');
    } catch { setFailed(true); } finally { setPending(false); }
  }
  return { onInstance, download, failed, pending };
}
