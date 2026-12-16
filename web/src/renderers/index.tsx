import type { QueryEvidence, ResultEnvelope, Widget } from '../api/types';
import { ApiError } from '../api/client';
import { cell, scalarIsUntrusted, validateBindings } from './rules';
import { validateVariant, type ViewVariant } from './variants';
import type { ChartRendererProps } from './ChartRenderer';
export { availableVariants, validateVariant, compareDecimal } from './variants';
export type { ViewVariant } from './variants';
export { exportSvg, exportPng } from './exportChart';
const EMPTY_CODES: readonly string[] = [];
import { ChartRenderer } from './ChartRenderer';
import { displayLabel, formatExactDecimal, t, errorText, type Locale } from '../i18n/messages';

export function Completeness({ result, locale }: { result: ResultEnvelope; locale: Locale }) {
  const quality = result.completeness;
  return <div className={'quality quality-' + quality.status} data-testid="completeness">
    <span>{t(locale, quality.status)}</span><span>{t(locale, 'rows')}: {result.row_count}</span>
    {quality.missing_cells > 0 && <span>{t(locale, 'missingCells')}: {quality.missing_cells}</span>}
    {quality.reason_code && <span>{t(locale, 'reason')}: {t(locale, quality.reason_code)}</span>}
    {quality.expected_entities !== null && <span>{t(locale, 'coverage')}: {quality.observed_entities ?? '—'} / {quality.expected_entities}</span>}
  </div>;
}
export function DataTable({ result, locale }: { result: ResultEnvelope; locale: Locale }) {
  return <div className="table-scroll"><table data-testid="renderer-table">
    <thead><tr>{result.columns.map(c => <th key={c.field_id}>{displayLabel(locale, c.label)}{c.unit && <small>{displayLabel(locale, c.unit)}</small>}</th>)}</tr></thead>
    <tbody>{result.rows.map((row, i) => <tr key={i}>{row.map((_, j) => {
      const value = cell(result, i, j), column = result.columns[j];
      return <td key={column.field_id} className={['integer', 'decimal'].includes(column.logical_type) ? 'numeric' : ''}
        data-quality={value.status} title={value.status === 'complete' ? undefined : t(locale, value.status)}>
        {value.value === null ? <span className="missing">— <small>{t(locale, 'missing')}</small></span> : String(value.value)}
      </td>;
    })}</tr>)}</tbody></table>{!result.rows.length && <p className="empty">{t(locale, 'empty')}</p>}</div>;
}
export function NumberRenderer({ result, locale, grouped = false }: { result: ResultEnvelope; locale: Locale; grouped?: boolean }) {
  const index = result.columns.findIndex(c => c.field_id === 'value'), column = result.columns[index];
  const value = cell(result, 0, index);
  const untrusted = scalarIsUntrusted(result);
  return <div className="number-display" data-testid="renderer-number">
    <span className="metric-label">{displayLabel(locale, column.label)}</span>
    <strong>{value.value === null || untrusted ? '—' : grouped ? formatExactDecimal(String(value.value)) : String(value.value)}</strong>
    <span className="unit">{displayLabel(locale, column.unit ?? '')}</span>
    {(value.value === null || untrusted) && <span>{t(locale, untrusted ? result.completeness.status : result.completeness.status === 'empty' ? 'empty' : 'missing')}</span>}
  </div>;
}
export function CoverageRenderer({ result, locale }: { result: ResultEnvelope; locale: Locale }) {
  const q = result.completeness;
  const visible = q.status !== 'truncated' && q.status !== 'coverage_unknown' &&
    q.observed_entities !== null && q.expected_entities !== null;
  const valueIndex = result.columns.findIndex(c => c.field_id === 'value');
  const entityIndex = result.columns.findIndex(c => c.field_id !== 'value');
  const missing = entityIndex < 0 ? [] : result.rows.flatMap((row, i) =>
    cell(result, i, valueIndex).value === null ? [String(row[entityIndex])] : []);
  return <div className="number-display" data-testid="renderer-coverage_kpi">
    <span className="metric-label">{t(locale, 'coverage')}</span>
    <strong>{visible ? `${q.observed_entities} / ${q.expected_entities}` : '—'}</strong>
    <span>{t(locale, q.status)}</span>
    {missing.length > 0 && <span>{t(locale, 'missing')}: {missing.join(', ')}</span>}
    {q.missing_cells > 0 && <span>{t(locale, 'missingCells')}: {q.missing_cells}</span>}
    {q.reason_code && <span>{t(locale, q.reason_code)}</span>}
  </div>;
}
export interface RendererProps {
  result: ResultEnvelope;
  widget: Widget;
  locale: Locale;
  variant?: ViewVariant;
  /** Evidence from the same authorized run binding as result. */
  evidence?: QueryEvidence;
  explanationCodes?: readonly string[];
  onInstance?: ChartRendererProps['onInstance'];
}
export function Renderer({ result, widget, locale, variant = widget.type, evidence, explanationCodes,
  onInstance }: RendererProps) {
  const codes = evidence?.explanation_codes ?? explanationCodes ?? EMPTY_CODES;
  try {
    if (evidence && (evidence.workspace_id !== result.workspace_id || evidence.query_id !== result.query_id ||
      Object.keys(result.pins).some(key => result.pins[key as keyof typeof result.pins] !== evidence.pins[key as keyof typeof evidence.pins])))
      throw new ApiError({ code: 'invalid_bindings', message_key: '', retryable: false, safe_context: {} });
    validateVariant(result, widget, variant, codes);
  }
  catch (error) {
    const alert = <p role="alert">{errorText(locale, error instanceof ApiError ? error.info : { code: 'invalid_bindings', message_key: '', retryable: false, safe_context: {} })}</p>;
    // Valid exact data remains available when geometry or a display variant is unsafe.
    if (error instanceof ApiError && error.info.code === 'unsupported_display') {
      try { validateBindings(widget, result); return <>{alert}<Completeness result={result} locale={locale}/><DataTable result={result} locale={locale}/></>; } catch { /* Reject invalid bindings. */ }
    }
    return alert;
  }
  return <><Completeness result={result} locale={locale}/>
    {variant === 'number' || variant === 'kpi' ? <NumberRenderer result={result} locale={locale} grouped={variant === 'kpi'}/> :
      variant === 'coverage_kpi' ? <CoverageRenderer result={result} locale={locale}/> :
      variant === 'table' ? <DataTable result={result} locale={locale}/> : <div data-testid={'renderer-' + variant}>
      <ChartRenderer result={result} widget={widget} locale={locale} variant={variant} explanationCodes={codes} onInstance={onInstance}/>
      {!result.rows.length && <p className="empty">{t(locale, 'empty')}</p>}
      <details className="chart-data"><summary>{t(locale, 'table')}</summary><DataTable result={result} locale={locale}/></details>
    </div>}</>;
}
