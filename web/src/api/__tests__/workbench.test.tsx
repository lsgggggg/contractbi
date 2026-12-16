import { test, expect } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { ApiClient, localError } from '../client';
import { consumeEvents, EventCursor, EventFrames } from '../events';
import { catalog, clarification, event, evidence, job, view } from './fixtures';
import { reduceView, emptyState, RequestEpoch } from '../../features/requests/state';
import { editProposal, refreshProposal } from '../../features/dashboards/edits';
import { answerOptions, Clarification } from '../../features/clarification/Clarification';
import { catalogChoices, StructuredQuery } from '../../features/structured_query/StructuredQuery';
import { SourceDrawer } from '../../features/sources/SourceDrawer';
import { keys, t, errorText } from '../../i18n/messages';
import { submission } from '../../features/requests/RequestForm';
import { PresetDemoLabel } from '../../features/requests/PresetDemoLabel';
import type { RequestProposal, RequestSubmission } from '../types';
test('workbench.UNIT.web_edit_no_query', async () => {
  const v = view(), before = JSON.stringify(v), requests: string[] = [];
  const transport: typeof fetch = async (path) => { requests.push(String(path)); return Response.json(job()); };
  const api = new ApiClient('workspace1', 'csrf_test', transport);
  await api.edit(editProposal(v, v.version.document_snapshot.widgets[0], { kind: 'restyle', title: 'Renamed' }, 'edit1'), 'key1');
  expect(requests).toEqual(['/api/v1/workspaces/workspace1/dashboards/dashboard1/edits']); expect(JSON.stringify(v)).toBe(before);
});
test('workbench.UNIT.web_switch_table_no_query', () => { const v = view(), w = v.version.document_snapshot.widgets[0], p = editProposal(v, w, { kind: 'switch_table' }, 'edit1'); expect(p.base_version_id).toBe('version1'); expect(p.action).toEqual({ kind: 'switch_table' }); expect(w.type).toBe('number'); });
test('workbench.UNIT.web_edit_scope_base', () => { const v = view(), p = editProposal(v, v.version.document_snapshot.widgets[0], { kind: 'restyle', color_token: 'blue' }, 'edit1'); expect(p.workspace_id).toBe('workspace1'); expect(p.base_version_id).toBe('version1'); expect(p.provenance.parents).toEqual(['version1']); expect(p.action).not.toHaveProperty('title'); });
test('workbench.UNIT.web_edit_denied', () => { const v = view(); v.binding = null; expect(() => editProposal(v, v.version.document_snapshot.widgets[0], { kind: 'switch_table' }, 'edit1')).toThrow('stale_authorization'); });
test('workbench.UNIT.web_refresh_cas', () => { const v = view(), p = refreshProposal(v, { kind: 'same_snapshot' }); expect(p).toEqual({ base_version_id: 'version1', expected_binding_revision: 2, target: { kind: 'same_snapshot' } }); });
test('workbench.UNIT.web_new_source_explicit', () => { const v = view(), before = JSON.stringify(v); const p = refreshProposal(v, { kind: 'new_source', source_snapshot_id: 'source_new', catalog_release_id: 'catalog_new' }); expect(p.target).toEqual({ kind: 'new_source', source_snapshot_id: 'source_new', catalog_release_id: 'catalog_new' }); expect(JSON.stringify(v)).toBe(before); });
test('workbench.UNIT.web_locale_complete', () => {
  for (const key of keys) { expect(t('en', key)).not.toBe(key); expect(t('zh-CN', key)).not.toBe(key); }
  for (const locale of ['en', 'zh-CN'] as const) {
    const html = renderToStaticMarkup(<PresetDemoLabel mode="offline_scenario" hasAnswer locale={locale}/>);
    expect(html).toContain(locale === 'en' ? 'Preset question demo' : '预设问题演示');
    expect(html).toContain('data-testid="preset-demo-label"'); expect(html).not.toContain('hidden');
    for (const mode of ['live', 'structured', undefined] as const)
      expect(renderToStaticMarkup(<PresetDemoLabel mode={mode} hasAnswer locale={locale}/>)).toBe('');
    expect(renderToStaticMarkup(<PresetDemoLabel mode="offline_scenario" hasAnswer={false} locale={locale}/>)).toBe('');
  }
});
test('workbench.UNIT.web_error_locale', () => { expect(errorText('en', localError('version_conflict').info)).toContain('Reload'); expect(errorText('zh-CN', localError('version_conflict').info)).toContain('重载'); });
test('workbench.UNIT.web_failure_clears_previous', () => { const state = { ...emptyState, view: view() }; const next = reduceView(state, { kind: 'error', error: localError('query_timeout').info }); expect(next.view).toBeNull(); expect(next.result).toBeNull(); expect(next.facts).toBeNull(); });
test('workbench.UNIT.web_permission_clears_previous', () => { const next = reduceView({ ...emptyState, view: view() }, { kind: 'error', error: localError('access_denied').info }); expect(next.view).toBeNull(); expect(next.error?.code).toBe('access_denied'); });
test('workbench.UNIT.web_new_request_clears_previous', () => { expect(reduceView({ ...emptyState, view: view() }, { kind: 'start' })).toEqual(emptyState); });
test('workbench.UNIT.web_unsupported_clears_previous', () => { const j = job('completed'); j.outcome = 'unsupported'; const next = reduceView({ ...emptyState, view: view() }, { kind: 'job', job: j }); expect(next.view).toBeNull(); });
test('workbench.UNIT.web_stale_response', () => { const epoch = new RequestEpoch(), first = epoch.start(), second = epoch.start(); expect(epoch.accepts(first)).toBe(false); expect(epoch.accepts(second)).toBe(true); });
test('workbench.UNIT.web_sse_dedupe', () => { const cursor = new EventCursor('job1'); expect(cursor.accept(event(1))).toBe(true); expect(cursor.accept(event(1))).toBe(false); expect(cursor.last).toBe(1); });
test('workbench.UNIT.web_sse_conflicting_replay', () => { const cursor = new EventCursor('job1'); cursor.accept(event()); expect(() => cursor.accept({ ...event(), state: 'failed' })).toThrow('invalid_contract'); });
test('workbench.UNIT.web_sse_wrong_job', () => { expect(() => new EventCursor('job2').accept(event())).toThrow('invalid_contract'); });
test('workbench.UNIT.web_sse_out_of_order', () => { const cursor = new EventCursor('job1'); cursor.accept(event(2)); expect(cursor.accept(event(1))).toBe(false); expect(cursor.last).toBe(2); });
test('workbench.UNIT.web_sse_chunked', async () => {
  const frame = 'id: 1\nevent: task\ndata: ' + JSON.stringify(event()) + '\n\n', encoder = new TextEncoder();
  const response = new Response(new ReadableStream({ start(controller) { for (let i = 0; i < frame.length; i += 7) controller.enqueue(encoder.encode(frame.slice(i, i + 7))); controller.close(); } }), { headers: { 'content-type': 'text/event-stream' } });
  const seq: number[] = []; await consumeEvents(response, new EventCursor('job1'), e => { seq.push(e.seq); }); expect(seq).toEqual([1]);
});
test('workbench.UNIT.web_sse_denied', async () => { await expect(consumeEvents(new Response('', { status: 403 }), new EventCursor('job1'), () => undefined)).rejects.toThrow('access_denied'); });
test('workbench.UNIT.web_sse_frame_id', async () => { const frame = 'id: 9\nevent: task\ndata: ' + JSON.stringify(event()) + '\n\n'; await expect(consumeEvents(new Response(frame, { headers: { 'content-type': 'text/event-stream' } }), new EventCursor('job1'), () => undefined)).rejects.toThrow('invalid_contract'); });
test('workbench.UNIT.web_sse_heartbeat', () => { const frames = new EventFrames(); expect(frames.push(': heartbeat\n\n')).toEqual([]); });
test('workbench.UNIT.web_catalog_names', () => {
  const html = renderToStaticMarkup(<StructuredQuery catalog={catalog} locale="en" busy={false} submit={() => undefined}/>);
  expect(html).toContain('Delivered parcels'); expect(html).toContain('Delivery day');
  expect(html).toContain('aria-label="Metric"');
  const proposal: RequestProposal = { schema_version:'openbi/request_proposal/v1',object_id:'client_proposal',workspace_id:catalog.workspace_id,
    provenance:{origin:'user',producer:'openbi_web',parents:[catalog.object_id]},intent:'query',metric_ids:['m_parcels'],dimension_ids:[],filters:[],time:null,operator:'sum',display:'number'};
  expect(submission(proposal,'en','both','client_request').provenance.parents).toEqual([catalog.object_id]);
  expect(submission(proposal,'en','both','client_request').provenance.parents).not.toContain(proposal.object_id);
});
test('workbench.UNIT.web_catalog_hidden', () => { const next = { ...catalog, metrics: [...catalog.metrics, { metric_id: 'hidden', contract_id: 'hidden_contract', label: 'Hidden label' }] }; expect(catalogChoices(next).metrics.map(m => m.metric_id)).toEqual(['m_parcels']); });
test('workbench.UNIT.web_clarification_issued_ids', async () => {
  expect(answerOptions(clarification, { question1: 'option1' }, 0)).toEqual({ clarification_id: 'clarification1', answers: [{ question_id: 'question1', option_id: 'option1' }] });
  expect(renderToStaticMarkup(<Clarification set={clarification} locale="en" submit={() => undefined}/>)).toContain('option1');
  const requests: string[] = [];
  const transport: typeof fetch = async path => { requests.push(String(path)); return Response.json(clarification); };
  expect(await new ApiClient('workspace1', '', transport).clarification('job1', 'clarification1')).toEqual(clarification);
  expect(requests).toEqual(['/api/v1/workspaces/workspace1/jobs/job1/clarifications/clarification1']);
});
test('workbench.UNIT.web_clarification_invalid', () => { expect(() => answerOptions(clarification, { question1: 'invented' }, 0)).toThrow('invalid_contract'); });
test('workbench.UNIT.web_clarification_expired', () => { expect(() => answerOptions(clarification, { question1: 'option1' }, Date.parse('2100-01-01'))).toThrow('clarification_required'); });
test('workbench.UNIT.web_evidence_redacted', () => { const html = renderToStaticMarkup(<SourceDrawer view={view()} catalog={catalog} locale="en" close={() => undefined}/>); expect(html).toContain('redacted'); expect(html).toContain('contract1'); expect(html).toContain('catalog1'); });
test('workbench.UNIT.web_evidence_readonly_escaped', () => { const e = { ...evidence, explanation_codes: ['<script>alert(1)</script>'] }; const html = renderToStaticMarkup(<SourceDrawer view={{ ...view(), evidence: [e] }} catalog={catalog} locale="zh-CN" close={() => undefined}/>); expect(html).toContain('&lt;script&gt;'); expect(html).not.toContain('<script>'); expect(html).not.toContain('<input'); });
test('workbench.UNIT.web_api_idempotency_csrf', async () => {
  let observed: RequestInit | undefined;
  const transport: typeof fetch = async (_path, init) => { observed = init; return Response.json(job()); };
  const body: RequestSubmission = { schema_version: 'openbi/request_submission/v1', workspace_id: 'workspace1', object_id: 'request1', provenance: catalog.provenance, locale: 'en', output_mode: 'number', mode: 'offline_scenario', payload: { scenario_id: 'scenario1' } };
  await new ApiClient('workspace1', 'csrf_test', transport).submit(body, 'key1');
  expect(observed?.headers).toMatchObject({ 'Idempotency-Key': 'key1', 'X-CSRF-Token': 'csrf_test' }); expect(observed?.credentials).toBe('same-origin'); expect(observed?.cache).toBe('no-store');
});
test('workbench.UNIT.web_api_error_projection', async () => {
  const transport: typeof fetch = async () => Response.json({ error: localError('stale_authorization').info, request_id: null }, { status: 409 });
  await expect(new ApiClient('workspace1', '', transport).result('result1')).rejects.toThrow('stale_authorization');
});
test('workbench.UNIT.web_api_route_escape', () => { expect(() => new ApiClient('../other', '').path('/requests')).toThrow('invalid_contract'); });
