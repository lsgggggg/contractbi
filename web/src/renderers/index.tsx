import type { ResultEnvelope, Widget } from '../api/types';
import { ApiError } from '../api/client';
import { cell, validateBindings } from './rules';
import { ChartRenderer } from './ChartRenderer';
import { displayLabel, t, errorText, type Locale } from '../i18n/messages';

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
export function NumberRenderer({ result, locale }: { result: ResultEnvelope; locale: Locale }) {
  const index = result.columns.findIndex(c => c.field_id === 'value'), column = result.columns[index];
  const value = cell(result, 0, index);
  const untrusted = ['incomplete', 'coverage_unknown'].includes(result.completeness.status);
  return <div className="number-display" data-testid="renderer-number">
    <span className="metric-label">{displayLabel(locale, column.label)}</span>
    <strong>{value.value === null || untrusted ? '—' : String(value.value)}</strong>
    <span className="unit">{displayLabel(locale, column.unit ?? '')}</span>
    {(value.value === null || untrusted) && <span>{t(locale, untrusted ? result.completeness.status : result.completeness.status === 'empty' ? 'empty' : 'missing')}</span>}
  </div>;
}
export function Renderer({ result, widget, locale }: { result: ResultEnvelope; widget: Widget; locale: Locale }) {
  try { validateBindings(widget, result); }
  catch (error) { return <p role="alert">{errorText(locale, error instanceof ApiError ? error.info : { code: 'invalid_bindings', message_key: '', retryable: false, safe_context: {} })}</p>; }
  return <><Completeness result={result} locale={locale}/>
    {widget.type === 'number' ? <NumberRenderer result={result} locale={locale}/> : widget.type === 'table' ? <DataTable result={result} locale={locale}/> : <div data-testid={'renderer-' + widget.type}>
      <ChartRenderer result={result} widget={widget} locale={locale}/>
      {!result.rows.length && <p className="empty">{t(locale, 'empty')}</p>}
      <details className="chart-data"><summary>{t(locale, 'table')}</summary><DataTable result={result} locale={locale}/></details>
    </div>}</>;
}
