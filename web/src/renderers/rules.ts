import type { ResultEnvelope, Widget, DashboardReadView, Grid } from '../api/types';
import { localError } from '../api/client';
export const RENDERER_VERSION = '0.1.0';
const samePins = (a: ResultEnvelope['pins'], b: ResultEnvelope['pins']) =>
  a.source_snapshot_id === b.source_snapshot_id && a.catalog_release_id === b.catalog_release_id &&
  a.compiler_version === b.compiler_version && a.contract_schema_version === b.contract_schema_version &&
  a.policy_version === b.policy_version && a.renderer_version === b.renderer_version;
export function validateLayout(grids: Grid[]) {
  if (grids.length < 1 || grids.length > 4) throw localError('invalid_bindings');
  for (const [i, a] of grids.entries()) {
    if (![a.x, a.y, a.w, a.h].every(Number.isSafeInteger) || a.x < 0 || a.y < 0 || a.w < 1 || a.h < 1 || a.x + a.w > 12) throw localError('invalid_bindings');
    if (grids.slice(0, i).some(b => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h)) throw localError('invalid_bindings');
  }
}
function timeKey(value: string): string {
  // Canonical UTC instant; compare every declared fraction without Number precision loss.
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.(\d+))?Z$/.exec(value);
  if (!match) throw localError('invalid_bindings');
  return match[1] + 'T' + match[2] + '.' + ((match[3] ?? '0').replace(/0+$/, '') || '0');
}
export function validateBindings(widget: Widget, result: ResultEnvelope) {
  if (result.pins.renderer_version !== RENDERER_VERSION) throw localError('unsupported_display');
  if (!['number', 'table', 'bar', 'line'].includes(widget.type)) throw localError('unsupported_display');
  const columns = result.columns, refs = widget.bindings;
  if (new Set(columns.map(c => c.field_id)).size !== columns.length || result.rows.length !== result.row_count || result.rows.some(r => r.length !== columns.length)) throw localError('invalid_bindings');
  if (result.rows.some(row => row.some((v, i) => v !== null && (columns[i].logical_type === 'integer' ? !Number.isSafeInteger(v) : columns[i].logical_type === 'decimal' ? typeof v !== 'string' || !/^-?(0|[1-9][0-9]*)(\.[0-9]+)?$/.test(v) : columns[i].logical_type === 'boolean' ? typeof v !== 'boolean' : typeof v !== 'string')))) throw localError('invalid_bindings');
  if (new Set(refs.map(r => r.role + ':' + r.field_id)).size !== refs.length || refs.some(b => !columns.some(c => c.field_id === b.field_id))) throw localError('invalid_bindings');
  const value = columns.find(c => c.field_id === 'value');
  if (widget.type === 'table') {
    if (refs.length !== columns.length || refs.some((b, i) => b.role !== 'detail' || b.field_id !== columns[i].field_id)) throw localError('invalid_bindings');
    return;
  }
  if (!value || !['decimal', 'integer'].includes(value.logical_type)) throw localError('invalid_bindings');
  if (widget.type === 'number') {
    if (refs.length !== 1 || refs[0].role !== 'value' || refs[0].field_id !== 'value' || result.rows.length !== 1) throw localError('invalid_bindings');
    return;
  }
  const x = refs.find(b => b.role === 'x'), y = refs.find(b => b.role === 'y');
  if (refs.length !== 2 || !x || y?.field_id !== 'value') throw localError('invalid_bindings');
  const index = columns.findIndex(c => c.field_id === x.field_id), type = columns[index].logical_type;
  if (!(widget.type === 'bar' ? ['string', 'date'] : ['date', 'datetime']).includes(type)) throw localError('invalid_bindings');
  const points = result.rows.map(row => row[index]);
  if (points.some(p => typeof p !== 'string')) throw localError('invalid_bindings');
  if (widget.type === 'line') {
    const order = points.map(p => type === 'datetime' ? timeKey(String(p)) : String(p));
    if (order.some((p, i) => i > 0 && p <= order[i - 1])) throw localError('invalid_bindings');
  }
}
export function scalarIsUntrusted(result: ResultEnvelope): boolean {
  return ['incomplete', 'coverage_unknown', 'truncated'].includes(result.completeness.status);
}
export function cell(result: ResultEnvelope, row: number, col: number) {
  const quality = result.cell_quality.find(c => c.row_index === row && c.field_id === result.columns[col].field_id);
  const value = result.rows[row][col];
  const status = quality?.status ?? (value === null ? 'missing' : 'complete');
  return { value: status === 'complete' ? value : null, status, raw: value };
}
export function resolveResult(view: DashboardReadView, widget: Widget) {
  const binding = view.binding, version = view.version, doc = version.document_snapshot;
  if (!binding || view.refresh.state === 'denied') throw localError('stale_authorization');
  if (binding.workspace_id !== version.workspace_id || binding.version_id !== version.object_id || binding.dashboard_id !== version.dashboard_id || binding.revision !== view.binding_revision || doc.workspace_id !== version.workspace_id || doc.renderer_version !== RENDERER_VERSION) throw localError('invalid_bindings');
  if (binding.entries.length !== doc.widgets.length || new Set(binding.entries.map(e => e.widget_id)).size !== doc.widgets.length) throw localError('invalid_bindings');
  if (new Set(doc.widgets.map(w => w.widget_id)).size !== doc.widgets.length || doc.query_ids.length !== 1) throw localError('invalid_bindings');
  for (const [objects, field] of [[view.results, 'result_id'], [view.facts, 'fact_set_id'], [view.evidence, 'evidence_id']] as const) {
    const expected = new Set(binding.entries.map(e => e[field]));
    if (objects.length !== expected.size || new Set(objects.map(o => o.object_id)).size !== expected.size || objects.some(o => !expected.has(o.object_id))) throw localError('invalid_bindings');
  }
  const entry = binding.entries.find(e => e.widget_id === widget.widget_id);
  if (!entry || entry.document_query_id !== widget.query_id || !doc.query_ids.includes(widget.query_id)) throw localError('invalid_bindings');
  const results = view.results.filter(r => r.object_id === entry.result_id), result = results[0];
  const fact = view.facts.find(f => f.object_id === entry.fact_set_id), evidence = view.evidence.find(e => e.object_id === entry.evidence_id);
  if (results.length !== 1 || !fact || !evidence || result.query_id !== entry.query_id || result.execution_id !== entry.execution_id || result.data_revision !== entry.data_revision || result.workspace_id !== version.workspace_id || result.authorization_fingerprint !== binding.authorization_fingerprint || fact.result_id !== result.object_id || fact.workspace_id !== version.workspace_id || evidence.workspace_id !== version.workspace_id || evidence.query_id !== entry.query_id || evidence.plan_id !== entry.plan_id || !samePins(result.pins, entry.pins) || !samePins(evidence.pins, entry.pins)) throw localError('invalid_bindings');
  validateBindings(widget, result); return result;
}

/** Resolve the evidence through the same checked run binding used for result access. */
export function resolveEvidence(view: DashboardReadView, widget: Widget) {
  resolveResult(view, widget);
  const entry = view.binding!.entries.find(e => e.widget_id === widget.widget_id)!;
  return view.evidence.find(e => e.object_id === entry.evidence_id)!;
}
