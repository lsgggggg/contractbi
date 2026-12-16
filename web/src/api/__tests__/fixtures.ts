// Typed synthetic backend doubles. Never evidence of a real app/browser chain.
import type { AuthorizedCatalog, ClarificationSet, DashboardReadView, FactSet, JobSnapshot, QueryEvidence, ResultEnvelope, TaskEvent, Widget } from '../types';
export const hash = 'sha256:' + '1'.repeat(64), clock = '2026-10-02T00:00:00Z';
export const provenance = { origin: 'synthetic' as const, producer: 'web_fixture', parents: [] };
export const pins = { source_snapshot_id: 'source1', catalog_release_id: 'catalog1', compiler_version: '0.1.0', contract_schema_version: '1.0.0' as const, policy_version: 1, renderer_version: '0.1.0' };
export const completeness = { status: 'complete' as const, expected_entities: null, observed_entities: null, missing_cells: 0, reason_code: null };
export function result(chart = false): ResultEnvelope {
  return { schema_version: 'openbi/result_envelope/v1', object_id: 'result1', workspace_id: 'workspace1', provenance, query_id: 'query_actual', execution_id: 'execution1', as_of: clock,
    data_revision: 'revision1', authorization_fingerprint: hash, pins: { ...pins }, completeness: { ...completeness },
    columns: chart ? [{ field_id: 'category', label: 'Delivery day', logical_type: 'date', nullable: false, unit: null }, { field_id: 'value', label: 'Parcels', logical_type: 'decimal', nullable: true, unit: 'items' }] : [{ field_id: 'value', label: 'Parcels', logical_type: 'decimal', nullable: true, unit: 'items' }],
    rows: chart ? [['2026-09-27', '11.00'], ['2026-09-28', '0.00'], ['2026-09-29', null], ['2026-09-30', '14.00']] : [['38.00']], row_count: chart ? 4 : 1,
    cell_quality: chart ? [{ row_index: 2, field_id: 'value', status: 'missing' }] : [] };
}
export function widget(type: Widget['type']): Widget {
  return { widget_id: 'widget1', query_id: 'query_anchor', type, title: 'Trusted result', grid: { x: 0, y: 0, w: 12, h: 4 }, style: { color_token: 'ink', show_labels: true },
    bindings: type === 'number' ? [{ role: 'value', field_id: 'value' }] : type === 'table' ? [{ role: 'detail', field_id: 'category' }, { role: 'detail', field_id: 'value' }] : [{ role: 'x', field_id: 'category' }, { role: 'y', field_id: 'value' }] };
}
export const evidence: QueryEvidence = { schema_version: 'openbi/query_evidence/v1', object_id: 'evidence1', workspace_id: 'workspace1', provenance, query_id: 'query_actual', plan_id: 'plan1', pins, dialect: 'duckdb', ast_hash: hash,
  metric_ids: ['m_parcels'], contract_ids: ['contract1'], parameter_names: ['p1'], explanation_codes: ['sum'], redacted: true, sql_template: null };
export function facts(r = result()): FactSet { return { schema_version: 'openbi/fact_set/v1', object_id: 'facts1', workspace_id: 'workspace1', provenance,
  result_id: r.object_id, completeness: r.completeness, facts: [{ fact_id: 'fact1', kind: 'scalar', field_id: 'value', row_index: 0, value: '38.00', unit: 'items' }] }; }
export function view(): DashboardReadView {
  const r = result();
  return { version: { schema_version: 'openbi/document_version/v1', object_id: 'version1', workspace_id: 'workspace1', provenance, dashboard_id: 'dashboard1', parent_version_id: null, base_version_id: null, created_at: clock, created_by: 'reader1', change_kind: 'create', content_hash: hash, recipe_plan_ids: ['plan1'],
    document_snapshot: { schema_version: 'openbi/dashboard_document/v1', object_id: 'dashboard1', workspace_id: 'workspace1', provenance, title: 'Parcels', locale: 'en', catalog_release_id: 'catalog_initial', renderer_version: '0.1.0', query_ids: ['query_anchor'], widgets: [widget('number')] } },
    binding_revision: 2, refresh: { state: 'ready', job_id: 'job1', error: null }, results: [r], facts: [facts(r)], evidence: [evidence],
    binding: { binding_id: 'binding1', workspace_id: 'workspace1', dashboard_id: 'dashboard1', version_id: 'version1', actor_id: 'reader1', auth_version: 1, authorization_fingerprint: hash, revision: 2, base_binding_revision: 1, run_id: 'run1', job_id: 'job1', mode: 'same_snapshot', created_at: clock,
      entries: [{ widget_id: 'widget1', document_query_id: 'query_anchor', recipe_id: 'recipe1', plan_id: 'plan1', query_id: 'query_actual', execution_id: 'execution1', result_id: 'result1', fact_set_id: 'facts1', evidence_id: 'evidence1', pins, data_revision: 'revision1' }] } };
}
export function job(state: JobSnapshot['state'] = 'running'): JobSnapshot {
  return { schema_version: 'openbi/job_snapshot/v1', object_id: 'job1', workspace_id: 'workspace1', provenance, request_id: 'request1', state, outcome: state === 'completed' ? 'answered' : null, mode: 'structured', output_mode: 'both', clarification_id: null, last_seq: 0, error: null,
    outputs: { plan_id: null, result_ids: [], fact_set_id: null, document_id: null, version_id: null, run_binding_id: null }, budget: { attempts_used: 0, attempts_reserved: 0, input_tokens: null, output_tokens: null, usage_status: 'not_called' } };
}
export function event(seq = 1): TaskEvent { return { schema_version: 'openbi/task_event/v1', object_id: 'event_' + seq, workspace_id: 'workspace1', provenance,
  job_id: 'job1', request_id: 'request1', seq, kind: 'state_changed', state: 'running', stage: 'planning', artifact_ref: null, error: null, occurred_at: clock }; }
export const catalog: AuthorizedCatalog = { schema_version: 'openbi/catalog_release/v1', object_id: 'catalog1', workspace_id: 'workspace1', provenance,
  approved_by: 'owner1', content_hash: hash, contract_ids: ['contract1'], release_no: 1, published_at: clock, status: 'published', source_snapshot_id: 'source1', relations: [],
  metrics: [{ metric_id: 'm_parcels', contract_id: 'contract1', label: 'Delivered parcels' }],
  dimensions: [{ dimension_id: 'd_day', label: 'Delivery day', field: { table_id: 'table1', column_id: 'day' }, entity_domain: null }],
  allowed_metric_ids: ['m_parcels'], allowed_dimension_ids: ['d_day'], allowed_column_ids: ['day', 'parcels'] };
export const clarification: ClarificationSet = { schema_version: 'openbi/clarification_set/v1', object_id: 'clarification1', workspace_id: 'workspace1', provenance,
  request_id: 'request1', catalog_release_id: 'catalog1', auth_version: 1, expires_at: '2099-10-02T00:00:00Z', answered: [],
  questions: [{ slot: 'display', question_id: 'question1', message_key: 'display', options: [{ option_id: 'option1', label: 'Table', value: 'table' }] }] };
