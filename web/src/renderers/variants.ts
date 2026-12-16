import type { ResultEnvelope, Widget } from '../api/types';
import { localError } from '../api/client';
import { cell, validateBindings } from './rules';

export type ViewVariant = 'number' | 'kpi' | 'coverage_kpi' | 'bar' | 'hbar' | 'donut' |
  'area' | 'line' | 'heatmap' | 'multi_line' | 'table';
export const VIEW_VARIANTS: readonly ViewVariant[] = [
  'number', 'kpi', 'coverage_kpi', 'bar', 'hbar', 'donut', 'area', 'line', 'heatmap', 'multi_line', 'table',
];
const decimalPattern = /^(-?)(0|[1-9][0-9]*)(?:\.([0-9]+))?$/;
function decimalParts(value: string) {
  const match = decimalPattern.exec(value);
  if (!match) throw localError('invalid_bindings');
  const fraction = (match[3] ?? '').replace(/0+$/, '');
  return { negative: match[1] === '-' && (match[2] !== '0' || fraction !== ''), whole: match[2], fraction };
}
/** Exact ordering is independent of floating point chart geometry. */
export function compareDecimal(a: string, b: string): number {
  const x = decimalParts(a), y = decimalParts(b);
  if (x.negative !== y.negative) return x.negative ? -1 : 1;
  const width = Math.max(x.fraction.length, y.fraction.length);
  const left = x.whole + '.' + x.fraction.padEnd(width, '0');
  const right = y.whole + '.' + y.fraction.padEnd(width, '0');
  const magnitude = x.whole.length === y.whole.length ? (left < right ? -1 : left > right ? 1 : 0) :
    x.whole.length < y.whole.length ? -1 : 1;
  return x.negative ? -magnitude : magnitude;
}
export function exactPercentages(values: string[]): string[] {
  const parts = values.map(decimalParts);
  const scale = Math.max(0, ...parts.map(p => p.fraction.length));
  const units = parts.map(p => BigInt(p.whole + p.fraction.padEnd(scale, '0')));
  const total = units.reduce((sum, n) => sum + n, 0n);
  if (parts.some(p => p.negative) || total <= 0n) throw localError('unsupported_display');
  // Percentage rounded half up to two decimal places; original values stay untouched.
  return units.map(n => {
    const rounded = (n * 10000n * 2n + total) / (2n * total);
    return `${rounded / 100n}.${String(rounded % 100n).padStart(2, '0')}%`;
  });
}

export interface VariantProjection {
  valueIndex: number;
  categoryIndex: number;
  siteIndex: number;
  dayIndex: number;
  rowIndices: number[];
  sites: string[];
  days: string[];
}
/** Codes must come from the evidence bound to this authorized result, never labels or units. */
export function validateVariant(result: ResultEnvelope, widget: Widget, variant: ViewVariant,
  explanationCodes: readonly string[] = []): VariantProjection {
  validateBindings(widget, result);
  if (!VIEW_VARIANTS.includes(variant)) throw localError('unsupported_display');
  const valueIndex = result.columns.findIndex(c => c.field_id === 'value');
  const projection: VariantProjection = { valueIndex, categoryIndex: -1, siteIndex: -1, dayIndex: -1,
    rowIndices: result.rows.map((_, i) => i), sites: [], days: [] };
  if (variant === 'table') return projection;
  if (variant === 'coverage_kpi') {
    if (!explanationCodes.includes('exact_period_end') || valueIndex < 0) throw localError('unsupported_display');
    return projection;
  }
  if (variant === 'number' || variant === 'kpi') {
    if (widget.type !== 'number' || result.columns.length !== 1) throw localError('unsupported_display');
    return projection;
  }
  if (valueIndex < 0 || !['decimal', 'integer'].includes(result.columns[valueIndex].logical_type))
    throw localError('invalid_bindings');
  geometry(result.rows.map((_, i) => cell(result, i, valueIndex).value) as (string | number | null)[]);
  if (variant === 'heatmap' || variant === 'multi_line') {
    if (widget.type !== 'table' || result.columns.length !== 3) throw localError('unsupported_display');
    projection.siteIndex = result.columns.findIndex(c => c.logical_type === 'string');
    projection.dayIndex = result.columns.findIndex(c => c.logical_type === 'date');
    if (projection.siteIndex < 0 || projection.dayIndex < 0) throw localError('invalid_bindings');
    const seen = new Set<string>();
    for (const row of result.rows) {
      const site = row[projection.siteIndex], day = row[projection.dayIndex];
      if (typeof site !== 'string' || typeof day !== 'string' || !validDay(day)) throw localError('invalid_bindings');
      const key = JSON.stringify([site, day]);
      if (seen.has(key)) throw localError('invalid_bindings');
      seen.add(key);
    }
    projection.sites = [...new Set(result.rows.map(row => String(row[projection.siteIndex])))].sort();
    projection.days = [...new Set(result.rows.map(row => String(row[projection.dayIndex])))].sort();
    return projection;
  }
  if (!['bar', 'line'].includes(widget.type) || result.columns.length !== 2) throw localError('unsupported_display');
  projection.categoryIndex = result.columns.findIndex(c => c.field_id === widget.bindings.find(b => b.role === 'x')?.field_id);
  const category = projection.categoryIndex, column = result.columns[category];
  const labels = result.rows.map(row => row[category]);
  if (labels.some(v => typeof v !== 'string') || new Set(labels).size !== labels.length) throw localError('invalid_bindings');
  if (variant === 'line' || variant === 'area') {
    if (!['date', 'datetime'].includes(column.logical_type) ||
        (column.logical_type === 'date' && labels.some(v => !validDay(String(v)))) ||
        labels.some((v, i) => i > 0 && String(v) <= String(labels[i - 1]))) throw localError('invalid_bindings');
  }
  if (variant === 'donut') {
    const values = result.rows.map((_, i) => cell(result, i, valueIndex).value);
    if (!explanationCodes.includes('sum_confirmed_flow') ||
        explanationCodes.some(c => ['exact_period_end', 'count_rows'].includes(c)) ||
        result.completeness.status !== 'complete' || result.completeness.missing_cells !== 0 ||
        !values.length || values.some(v => v === null || compareDecimal(String(v), '0') < 0) ||
        !values.some(v => compareDecimal(String(v), '0') > 0)) throw localError('unsupported_display');
  }
  if (variant === 'hbar') projection.rowIndices.sort((a, b) => {
    const x = cell(result, a, valueIndex).value, y = cell(result, b, valueIndex).value;
    return x === null ? (y === null ? a - b : 1) : y === null ? -1 : compareDecimal(String(y), String(x)) || a - b;
  });
  return projection;
}
function validDay(day: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(day) && !Number.isNaN(Date.parse(day)) &&
    new Date(day).toISOString().slice(0, 10) === day;
}
export function availableVariants(result: ResultEnvelope, widget: Widget, codes: readonly string[] = []): ViewVariant[] {
  return VIEW_VARIANTS.filter(variant => { try { validateVariant(result, widget, variant, codes); return true; } catch { return false; } });
}

/** Shared scaling for geometry only. Reject overflow and loss of nonzero observations. */
export function geometry(values: (string | number | null)[]): { coordinates: (number | null)[]; exponent: number } {
  const orders = values.filter(v => v !== null && compareDecimal(String(v), '0') !== 0).map(v => {
    const p = decimalParts(String(v));
    return p.whole !== '0' ? p.whole.length - 1 : -(p.fraction.search(/[1-9]/) + 1);
  });
  const max = Math.max(...orders), min = Math.min(...orders);
  const exponent = max > 250 || (min < -250 && max < 0) ? max : 0;
  const coordinates = values.map(value => {
    if (value === null) return null;
    const text = String(value), p = decimalParts(text);
    if (compareDecimal(text, '0') === 0) return 0;
    const digits = (p.whole + p.fraction).replace(/^0+/, '');
    const order = p.whole !== '0' ? p.whole.length - 1 : -(p.fraction.search(/[1-9]/) + 1);
    const coordinate = Number((p.negative ? '-' : '') + digits[0] + '.' + digits.slice(1, 17) + 'e' + (order - exponent));
    if (!Number.isFinite(coordinate) || coordinate === 0) throw localError('unsupported_display');
    return coordinate;
  });
  return { coordinates, exponent };
}
