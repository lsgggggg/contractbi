import { afterEach, expect, test, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { ApiClient, ApiError, localError } from '../../../api/client';
import type { DashboardReadView } from '../../../api/types';
import { catalog, job, view, widget } from '../../../api/__tests__/fixtures';
import type { DemoBootstrap } from '../../demo/showcase';
import { BoardController } from '../loader';
import { boardStorageKey, defaultPreferences, readBoard, saveBoard, type StorageLike } from '../storage';
import { FocusDialog } from '../FocusDialog';
import { GovernedCard } from '../GovernedCard';
import { MegaBoard } from '../MegaBoard';
import { openFocusDialog, cancelFocusDialog } from '../dialogLifecycle';
import { textExport } from '../useCardExport';

const scenarios = ['total', 'records', 'closing', 'stations', 'trend', 'matrix', 'closing'];
const demo: DemoBootstrap = { enabled: true, mode: 'offline', workspace_id: 'workspace1', catalog_release_id: 'catalog1',
  default_actor_id: 'demo_editor', personas: [],
  presets: [...new Set(scenarios)].map(s => ({ scenario_id: s, metric_id: s === 'closing' ? 'm_stock' : s === 'records' ? 'm_records' : 'm_flow', mode: 'offline_scenario',
    title: { en: s, 'zh-CN': s }, description: { en: s, 'zh-CN': s } })),
  default_board: scenarios.map((s, i) => ({ card_id: 'card_' + i, scenario_id: s, metric_id: s === 'closing' ? 'm_stock' : s === 'records' ? 'm_records' : 'm_flow',
    span: { w: [4, 4, 4, 6, 6, 7, 5][i] }, default_variant: 'kpi', title: { en: s, 'zh-CN': s }, subtitle: { en: s, 'zh-CN': s } })) };
const fullCatalog = { ...catalog, allowed_metric_ids: ['m_flow', 'm_records', 'm_stock'] };
function memory() { const data = new Map<string, string>(); return { data, getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => { data.set(k, v); } }; }
function response(s: string, actor = 'demo_editor', amount = '107707.42'): DashboardReadView {
  const v = view(); v.version.dashboard_id = v.version.document_snapshot.object_id = 'dashboard_' + s;
  v.version.object_id = 'version_' + s; Object.assign(v.binding!, { actor_id: actor, dashboard_id: v.version.dashboard_id, version_id: v.version.object_id });
  v.results[0].rows = [[amount]]; v.evidence = [{ ...v.evidence[0], metric_ids: [s === 'closing' ? 'm_stock' : s === 'records' ? 'm_records' : 'm_flow'] }];
  return v;
}
function backend(options: { actor?: string; fail?: string; hold?: (s: string) => Promise<void> } = {}) {
  const requests: string[] = [], reads: string[] = [], keys: string[] = [], signals: AbortSignal[] = [];
  let inFlight = 0, maximum = 0;
  const api = new ApiClient('workspace1', 'private_csrf');
  vi.spyOn(api, 'submit').mockImplementation(async (body, key, signal) => {
    const s = (body.payload as { scenario_id: string }).scenario_id;
    requests.push(s); keys.push(key); if (signal) signals.push(signal); inFlight++; maximum = Math.max(maximum, inFlight);
    await options.hold?.(s);
    if (s === options.fail) { inFlight--; throw localError('not_ready'); }
    const j = job('completed'), v = response(s, options.actor);
    Object.assign(j, { object_id: 'job_' + s });
    Object.assign(j.outputs, { document_id: v.version.dashboard_id, version_id: v.version.object_id, run_binding_id: v.binding!.binding_id });
    return j;
  });
  vi.spyOn(api, 'dashboard').mockImplementation(async identifier => {
    reads.push(identifier); await Promise.resolve(); inFlight--;
    return response(identifier.replace('dashboard_', ''), options.actor, options.actor === 'demo_analyst' ? '27588.20' : '107707.42');
  });
  return { api, requests, reads, keys, signals, maximum: () => maximum };
}
async function settled(board: BoardController) { await vi.waitFor(() => expect(board.snapshot().cards.every(c => c.status !== 'loading')).toBe(true)); }
afterEach(() => { vi.restoreAllMocks(); });

test('default seven cards share one same-identity closing view and use no more than two full-lifecycle lanes', async () => {
  const b = backend(), board = new BoardController(); board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en');
  board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en');
  await settled(board);
  expect(board.snapshot().cards).toHaveLength(7); expect(board.snapshot().cards.every(c => c.status === 'ready')).toBe(true);
  expect(b.requests).toHaveLength(6); expect(b.requests.filter(s => s === 'closing')).toHaveLength(1);
  expect(board.snapshot().cards[2].view).toBe(board.snapshot().cards[6].view);
  expect(new Set(b.keys).size).toBe(6); expect(b.maximum()).toBeLessThanOrEqual(2);
  board.invalidate(); expect(board.snapshot().cards).toEqual([]);
});
test('a single card failure leaves the other cards ready', async () => {
  const b = backend({ fail: 'stations' }), board = new BoardController(); board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en');
  await settled(board); expect(board.snapshot().cards.filter(c => c.status === 'ready')).toHaveLength(6);
  expect(board.snapshot().cards[3].status).toBe('error');
});
test('old identity responses that ignore abort cannot repopulate cards, dialogs, sources or storage after role switch', async () => {
  let release!: () => void; const held = new Promise<void>(r => { release = r; });
  const old = backend({ hold: () => held }), next = backend({ actor: 'demo_analyst' }), storage = memory(), board = new BoardController(storage, 'https://local.test');
  board.activate(old.api, fullCatalog, demo, 'demo_editor', 'en');
  expect(old.requests).toHaveLength(2); board.focus('card_0'); board.source('card_1'); board.invalidate();
  expect(board.snapshot().cards).toEqual([]); expect(board.snapshot().focus).toBeNull(); expect(board.snapshot().source).toBeNull();
  expect(old.signals.every(s => s.aborted)).toBe(true);
  board.activate(next.api, { ...fullCatalog, allowed_metric_ids: ['m_flow'] }, demo, 'demo_analyst', 'en');
  await settled(board); release(); await new Promise(r => setTimeout(r, 20));
  expect(old.reads).toEqual([]); expect(old.requests).toHaveLength(2);
  expect(board.snapshot().cards.filter(c => c.status === 'denied')).toHaveLength(3);
  for (const c of board.snapshot().cards.filter(c => c.status === 'ready')) expect(c.view?.binding?.actor_id).toBe('demo_analyst');
  const html = renderToStaticMarkup(<MegaBoard board={board} catalog={fullCatalog} locale="en" edit={() => {}}/>);
  expect(html).not.toMatch(/107,?707\.42/); expect(html).toContain('27,588.20');
  expect(storage.data.has(boardStorageKey('https://local.test', 'workspace1', 'demo_editor'))).toBe(false);
});
test('same-role reactivation authenticates references and never uses previous in-memory values', async () => {
  const store = memory(), first = backend(), board = new BoardController(store, 'https://local.test');
  board.activate(first.api, fullCatalog, demo, 'demo_editor', 'en'); await settled(board);
  const restored = backend(), read = vi.spyOn(restored.api, 'dashboard');
  read.mockImplementation(async identifier => {
    if (identifier === 'dashboard_records') throw new ApiError(localError('not_ready').info, 404);
    if (identifier === 'dashboard_stations') throw new ApiError(localError('access_denied').info, 403);
    return response(identifier.replace('dashboard_', ''));
  });
  board.invalidate(); board.activate(restored.api, fullCatalog, demo, 'demo_editor', 'en'); await settled(board);
  expect(restored.requests).toEqual([]); expect(read).toHaveBeenCalledTimes(7);
  expect(board.snapshot().cards[1].denial).toBe('read_not_found'); expect(board.snapshot().cards[3].denial).toBe('read_denied');
  expect(board.snapshot().cards[1].view).toBeUndefined(); expect(board.snapshot().cards[0].status).toBe('ready');
});
test('local storage contains only projected references and preferences, partitioned by origin, workspace and actor', async () => {
  const storage = memory(), b = backend(), board = new BoardController(storage, 'https://local.test');
  board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en'); await settled(board);
  board.preferences({ density: 'inspect', sidebar: false, wide: true });
  const key = boardStorageKey('https://local.test', 'workspace1', 'demo_editor'), raw = storage.getItem(key)!;
  expect(raw).not.toMatch(/107707|27588|csrf|ResultEnvelope|result_envelope|FactSet|QueryEvidence|evidence|rows|pins/i);
  const saved = JSON.parse(raw); expect(Object.keys(saved)).toEqual(['cards', 'preferences']);
  for (const c of saved.cards) expect(Object.keys(c).sort()).toEqual(['card_id', 'dashboard_id', 'scenario_id', 'span', 'variant', 'widget_id']);
  expect(readBoard(storage, key)?.preferences).toEqual({ density: 'inspect', sidebar: false, wide: true });
  expect(new Set([key, boardStorageKey('https://other.test', 'workspace1', 'demo_editor'), boardStorageKey('https://local.test', 'workspace2', 'demo_editor'), boardStorageKey('https://local.test', 'workspace1', 'demo_analyst')]).size).toBe(4);
  saveBoard(storage, key, { cards: [{ card_id: 'one', dashboard_id: 'dashboard1', widget_id: 'widget1', span: 6, variant: 'table', view: response('total') } as never], preferences: defaultPreferences });
  expect(storage.getItem(key)).not.toContain('107707'); expect(storage.getItem(key)).not.toContain('view');
});
test('malformed local references fail closed and storage unavailability leaves a usable board', () => {
  const storage = memory(); storage.setItem('key', '{'); expect(readBoard(storage, 'key')).toBeNull();
  storage.setItem('key', JSON.stringify({ cards: [{ card_id: 'bad', dashboard_id: '../private', variant: 'table', span: 12 }] }));
  expect(readBoard(storage, 'key')).toBeNull();
  const unavailable: StorageLike = { getItem: () => { throw new Error(); }, setItem: () => { throw new Error(); } };
  expect(() => saveBoard(unavailable, 'key', { cards: [], preferences: defaultPreferences })).not.toThrow();
});
test('directory denial, denied job outcome and read 404 have distinct locked card messages', async () => {
  const b = backend(), board = new BoardController();
  vi.spyOn(b.api, 'submit').mockImplementation(async () => ({ ...job('completed'), outcome: 'denied' }));
  board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en'); await settled(board);
  expect(board.snapshot().cards[0].denial).toBe('job_denied');
  board.activate(backend().api, { ...fullCatalog, allowed_metric_ids: [] }, demo, 'demo_analyst', 'en'); await settled(board);
  const card = board.snapshot().cards[0]; expect(card.denial).toBe('catalog_denied');
  const html = renderToStaticMarkup(<GovernedCard card={card} board={board} locale="en" edit={() => {}}/>);
  expect(html).toContain('No query was submitted'); expect(html).not.toContain('403');
});
test('append, width, variant, removal and restore change only board references', async () => {
  const store = memory(), b = backend(), board = new BoardController(store); board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en'); await settled(board);
  const v = response('total'), before = JSON.stringify(v); board.add(v, 'widget1'); expect(board.snapshot().cards).toHaveLength(8);
  const card = board.snapshot().cards[7]; board.layout(card.reference.card_id, { span: 12, variant: 'table' });
  expect(board.snapshot().cards[7].reference).toMatchObject({ span: 12, variant: 'table' });
  board.remove(card.reference.card_id); expect(board.snapshot().cards).toHaveLength(7); expect(JSON.stringify(v)).toBe(before);
  const beforeRestore = b.requests.length; board.restore('en'); await settled(board); expect(b.requests).toHaveLength(beforeRestore); expect(board.snapshot().cards.map(c => c.reference.span)).toEqual([4, 4, 4, 6, 6, 7, 5]);
});
test('removed slots reject late operations within the same identity', async () => {
  let release!: () => void; const hold = new Promise<void>(r => { release = r; }); const b = backend({ hold: () => hold }), board = new BoardController();
  board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en'); board.remove('card_0'); release(); await settled(board);
  expect(board.snapshot().cards.find(c => c.reference.card_id === 'card_0')).toBeUndefined();
});
test('native dialog markup exposes variants, inline sources, exact table and both export actions without a Tab trap', () => {
  const v = response('closing'); v.version.document_snapshot.widgets = [widget('bar')]; v.results[0].columns = [
    { field_id: 'category', label: 'Site', logical_type: 'string', nullable: false, unit: null },
    { field_id: 'value', label: 'Meter', logical_type: 'decimal', nullable: true, unit: 'kWh' }];
  v.results[0].rows = [['North-A', '12000.00']]; v.evidence[0].explanation_codes = ['exact_period_end'];
  const html = renderToStaticMarkup(<FocusDialog card={{ status: 'ready', view: v, reference: { card_id: 'one', widget_id: 'widget1', dashboard_id: v.version.dashboard_id, span: 6, variant: 'hbar' } }}
    catalog={fullCatalog} locale="en" close={() => {}} changeVariant={() => {}}/>);
  expect(html).toContain('<dialog'); expect(html).toContain('aria-labelledby='); expect(html).toContain('focus-variant-hbar');
  expect(html).not.toContain('focus-variant-donut');
  for (const id of ['focus-export-svg', 'focus-export-png', 'focus-sources', 'focus-exact', 'focus-close']) expect(html).toContain(id);
  expect(html).toContain('Sources and metric contract'); expect(html).not.toContain('tabindex="-1"');
});
test('non-chart exports escape text and suppress incomplete scalar values', () => {
  const v = response('total'), r = v.results[0]; r.completeness.status = 'incomplete';
  const svg = textExport(r, { ...widget('number'), title: '<script>' }, 'kpi', 'en').renderToSVGString();
  expect(svg).toContain('&lt;script&gt;'); expect(svg).not.toContain('107707.42'); expect(svg).toContain('—');
});


test('native modal opens before rendering, returns focus on close, and handles Escape without intercepting Tab', () => {
  class Element { isConnected = true; focus = vi.fn(); }
  const trigger = new Element(), events: string[] = [];
  vi.stubGlobal('HTMLElement', Element); vi.stubGlobal('document', { activeElement: trigger });
  let frame!: FrameRequestCallback;
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => { frame = callback; return 12; });
  const cancel = vi.fn(); vi.stubGlobal('cancelAnimationFrame', cancel);
  const dialog = { open: false, showModal() { this.open = true; events.push('open'); }, close() { this.open = false; events.push('close'); } };
  try {
    const cleanup = openFocusDialog(dialog as HTMLDialogElement, () => events.push('render'));
    expect(events).toEqual(['open']); frame(0); expect(events).toEqual(['open', 'render']);
    const preventDefault = vi.fn(), close = vi.fn(); cancelFocusDialog({ preventDefault }, close);
    expect(preventDefault).toHaveBeenCalledOnce(); expect(close).toHaveBeenCalledOnce();
    cleanup(); expect(dialog.open).toBe(false); expect(trigger.focus).toHaveBeenCalledOnce(); expect(cancel).toHaveBeenCalledWith(12);
  } finally { vi.unstubAllGlobals(); }
});

test('new reads with mismatched bindings or a different actor cannot enter a card', async () => {
  const b = backend(), board = new BoardController();
  vi.spyOn(b.api, 'dashboard').mockImplementation(async identifier => response(identifier.replace('dashboard_', ''), 'other_actor'));
  board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en'); await settled(board);
  expect(board.snapshot().cards.every(c => c.status === 'error' && c.view === undefined)).toBe(true);
});


test('saved references still reach backend authorization after their metric disappears from the catalog', async () => {
  const store = memory(), b = backend(), board = new BoardController(store, 'https://local.test');
  board.activate(b.api, fullCatalog, demo, 'demo_editor', 'en'); await settled(board);
  const restored = backend(); vi.spyOn(restored.api, 'dashboard').mockRejectedValue(new ApiError(localError('access_denied').info, 404));
  board.activate(restored.api, { ...fullCatalog, allowed_metric_ids: [] }, demo, 'demo_editor', 'en'); await settled(board);
  expect(restored.api.dashboard).toHaveBeenCalledTimes(7); expect(restored.requests).toEqual([]);
  expect(board.snapshot().cards.every(c => c.denial === 'read_not_found' && c.view === undefined)).toBe(true);
});
