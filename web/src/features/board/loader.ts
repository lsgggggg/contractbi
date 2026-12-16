import { ApiClient, ApiError, localError } from '../../api/client';
import type { AuthorizedCatalog, DashboardReadView, JobSnapshot, RequestSubmission } from '../../api/types';
import { resolveEvidence, resolveResult } from '../../renderers/rules';
import { availableVariants } from '../../renderers/variants';
import type { Locale } from '../../i18n/messages';
import { presetSubmission, type DemoActor, type DemoBootstrap } from '../demo/showcase';
import { IdentityEpoch, type BoardCard, type BoardState, type DenialReason } from './state';
import { boardStorageKey, defaultPreferences, readBoard, saveBoard, type BoardPreferences, type CardReference, type StorageLike } from './storage';

class BoardDenied extends Error { constructor(public reason: DenialReason) { super(reason); } }
interface Task { controller: AbortController; run: () => Promise<void> }
interface IdentityContext {
  identity: number; api: ApiClient; actor: DemoActor; catalog: AuthorizedCatalog; demo: DemoBootstrap;
  key: string; active: number; queue: Task[]; controllers: Set<AbortController>;
  operations: Map<string, number>; slots: Map<string, AbortController>; cache: Map<string, Promise<DashboardReadView>>;
  submissions: Map<string, { body: RequestSubmission; key: string }>;
}
export function checkedView(view: DashboardReadView, workspace: string, actor: string, dashboard?: string) {
  if (view.version.workspace_id !== workspace || dashboard && view.version.dashboard_id !== dashboard) throw localError('invalid_bindings');
  if (!view.binding || view.refresh.state === 'denied') throw new BoardDenied('read_denied');
  if (view.binding.actor_id !== actor) throw localError('invalid_bindings');
  for (const widget of view.version.document_snapshot.widgets) { resolveResult(view, widget); resolveEvidence(view, widget); }
  return view;
}
export function waitForPoll(signal: AbortSignal, milliseconds = 180) {
  return new Promise<void>((resolve, reject) => {
    const aborted = () => { clearTimeout(timer); reject(new DOMException('Aborted', 'AbortError')); };
    const timer = setTimeout(() => { signal.removeEventListener('abort', aborted); resolve(); }, milliseconds);
    signal.addEventListener('abort', aborted, { once: true });
    if (signal.aborted) aborted();
  });
}

export class BoardController {
  readonly epoch = new IdentityEpoch();
  private state: BoardState = { identity: 0, cards: [], preferences: { ...defaultPreferences }, focus: null, source: null };
  private listeners = new Set<() => void>();
  private context?: IdentityContext;
  constructor(private storage?: StorageLike, private origin = globalThis.location?.origin ?? 'local', private concurrency: 1 | 2 = 2) {}
  snapshot = () => this.state;
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  private emit(update: Partial<BoardState>) { this.state = { ...this.state, ...update }; this.listeners.forEach(fn => fn()); }
  invalidate = () => {
    this.epoch.advance();
    const old = this.context; this.context = undefined;
    if (old) { old.queue.length = 0; old.controllers.forEach(c => c.abort()); old.slots.forEach(c => c.abort()); old.cache.clear(); old.submissions.clear(); }
    this.emit({ identity: this.epoch.token(), cards: [], focus: null, source: null, preferences: { ...defaultPreferences } });
  };
  activate(api: ApiClient, catalog: AuthorizedCatalog, demo: DemoBootstrap, actor: DemoActor, locale: Locale) {
    // Repeated activation of the same mounted identity cannot enqueue duplicate creations.
    if (this.context?.api === api) return;
    this.invalidate();
    const key = boardStorageKey(this.origin, api.workspace, actor), saved = readBoard(this.storage, key);
    const ctx: IdentityContext = { identity: this.epoch.token(), api, catalog, actor, demo, key, active: 0,
      queue: [], controllers: new Set(), cache: new Map(), operations: new Map(), slots: new Map(), submissions: new Map() };
    this.context = ctx;
    const refs = saved?.cards ?? this.defaults(ctx);
    this.emit({ preferences: saved?.preferences ?? { ...defaultPreferences }, cards: refs.map(reference => this.card(ctx, reference)) });
    for (const card of this.state.cards) this.load(ctx, card.reference.card_id, locale);
  }
  private defaults(ctx: IdentityContext): CardReference[] {
    return (ctx.demo.default_board ?? []).map(t => ({ card_id: t.card_id, scenario_id: t.scenario_id, span: t.span.w, variant: t.default_variant }));
  }
  private card(ctx: IdentityContext, reference: CardReference): BoardCard {
    const template = ctx.demo.default_board?.find(t => t.card_id === reference.card_id && t.scenario_id === reference.scenario_id);
    return { reference, template, status: 'loading' };
  }
  private current(ctx: IdentityContext) { return this.context === ctx && this.epoch.accepts(ctx.identity); }
  private persist() {
    if (this.context) saveBoard(this.storage, this.context.key, { cards: this.state.cards.map(c => c.reference), preferences: this.state.preferences });
  }
  private patch(ctx: IdentityContext, cardId: string, operation: number, update: Partial<BoardCard>) {
    if (!this.current(ctx) || ctx.operations.get(cardId) !== operation) return;
    this.emit({ cards: this.state.cards.map(c => c.reference.card_id === cardId ? { ...c, ...update } : c) });
    this.persist();
  }
  private pump(ctx: IdentityContext) {
    if (!this.current(ctx)) return;
    while (ctx.active < this.concurrency && ctx.queue.length) {
      const task = ctx.queue.shift()!;
      if (task.controller.signal.aborted) continue;
      ctx.active++;
      void task.run().finally(() => { ctx.controllers.delete(task.controller); ctx.active--; this.pump(ctx); });
    }
  }
  private schedule(ctx: IdentityContext, controller: AbortController, operation: () => Promise<DashboardReadView>) {
    ctx.controllers.add(controller);
    return new Promise<DashboardReadView>((resolve, reject) => {
      const abort = () => reject(new DOMException('Aborted', 'AbortError'));
      controller.signal.addEventListener('abort', abort, { once: true });
      ctx.queue.push({ controller, run: async () => {
        try { resolve(await operation()); } catch (error) { reject(error); }
        finally { controller.signal.removeEventListener('abort', abort); }
      } });
      this.pump(ctx);
    });
  }
  private async query(ctx: IdentityContext, scenario: string, signal: AbortSignal, locale: Locale, onJob: (id: string) => void) {
    let stable = ctx.submissions.get(scenario);
    if (!stable) {
      const preset = ctx.demo.presets.find(p => p.scenario_id === scenario);
      if (!preset) throw localError('invalid_contract');
      stable = { body: presetSubmission(preset, ctx.api.workspace, locale), key: crypto.randomUUID() };
      ctx.submissions.set(scenario, stable);
    }
    const guard = () => { if (signal.aborted || !this.current(ctx)) throw new DOMException('Aborted', 'AbortError'); };
    guard();
    let job = await ctx.api.submit(stable.body, stable.key, signal); guard();
    const jobId = job.object_id; onJob(jobId);
    const deadline = Date.now() + 120000;
    while (!['completed', 'failed', 'cancelled', 'interrupted', 'waiting_clarification'].includes(job.state)) {
      await waitForPoll(signal); guard();
      job = await ctx.api.job(jobId, signal); guard();
      if (job.object_id !== jobId || job.workspace_id !== ctx.api.workspace) throw localError('invalid_contract');
      if (Date.now() > deadline) throw localError('query_timeout');
    }
    if (job.outcome === 'denied') throw new BoardDenied('job_denied');
    if (job.state !== 'completed' || job.outcome !== 'answered') throw job.error ? new ApiError(job.error) : localError('not_ready');
    const out: JobSnapshot['outputs'] = job.outputs;
    if (!out.document_id || !out.version_id || !out.run_binding_id) throw localError('invalid_bindings');
    const view = checkedView(await ctx.api.dashboard(out.document_id, undefined, signal), ctx.api.workspace, ctx.actor, out.document_id); guard();
    if (view.version.object_id !== out.version_id || view.binding?.binding_id !== out.run_binding_id) throw localError('invalid_bindings');
    return view;
  }
  private load(ctx: IdentityContext, cardId: string, locale: Locale) {
    if (!this.current(ctx)) return;
    const card = this.state.cards.find(c => c.reference.card_id === cardId);
    if (!card) return;
    ctx.slots.get(cardId)?.abort();
    const slot = new AbortController(); ctx.slots.set(cardId, slot);
    const operation = (ctx.operations.get(cardId) ?? 0) + 1; ctx.operations.set(cardId, operation);
    const ref = card.reference, preset = ctx.demo.presets.find(p => p.scenario_id === ref.scenario_id);
    if (!ref.dashboard_id && preset && !ctx.catalog.allowed_metric_ids.includes(preset.metric_id)) {
      this.patch(ctx, cardId, operation, { status: 'denied', denial: 'catalog_denied', view: undefined }); return;
    }
    // Restore each reference through a fresh authorized GET, including repeated dashboard references.
    const cacheKey = ref.dashboard_id ? 'read:' + cardId + ':' + ref.dashboard_id : 'scenario:' + ref.scenario_id;
    let promise = ctx.cache.get(cacheKey);
    if (!promise) {
      const controller = new AbortController();
      promise = this.schedule(ctx, controller, async () => {
        if (!this.current(ctx) || controller.signal.aborted) throw new DOMException('Aborted', 'AbortError');
        return ref.dashboard_id
          ? checkedView(await ctx.api.dashboard(ref.dashboard_id, undefined, controller.signal), ctx.api.workspace, ctx.actor, ref.dashboard_id)
          : await this.query(ctx, ref.scenario_id!, controller.signal, locale, jobId => this.patch(ctx, cardId, operation, { jobId }));
      });
      ctx.cache.set(cacheKey, promise);
      void promise.catch(() => { if (ctx.cache.get(cacheKey) === promise) ctx.cache.delete(cacheKey); });
    }
    void promise.then(view => {
      if (!this.current(ctx) || slot.signal.aborted) return;
      const widget = ref.widget_id ? view.version.document_snapshot.widgets.find(w => w.widget_id === ref.widget_id) : view.version.document_snapshot.widgets[0];
      if (!widget) throw localError('invalid_bindings');
      const result = resolveResult(view, widget), evidence = resolveEvidence(view, widget);
      if (evidence.metric_ids.some(m => !ctx.catalog.allowed_metric_ids.includes(m))) throw new BoardDenied('read_denied');
      const choices = availableVariants(result, widget, evidence.explanation_codes);
      const variant = choices.includes(ref.variant) ? ref.variant : widget.type;
      const currentRef = this.state.cards.find(c => c.reference.card_id === cardId)?.reference ?? ref;
      this.patch(ctx, cardId, operation, { status: 'ready', view, jobId: view.binding?.job_id, denial: undefined, error: undefined,
        reference: { ...currentRef, dashboard_id: view.version.dashboard_id, widget_id: widget.widget_id, variant } });
    }).catch(error => {
      if (!this.current(ctx) || slot.signal.aborted) return;
      const reason = error instanceof BoardDenied ? error.reason : error instanceof ApiError && error.status === 404 ? 'read_not_found'
        : error instanceof ApiError && ['access_denied', 'stale_authorization'].includes(error.info.code) ? 'read_denied' : undefined;
      this.patch(ctx, cardId, operation, reason ? { status: 'denied', denial: reason, view: undefined } :
        { status: 'error', view: undefined, error: error instanceof ApiError ? error.info : localError('not_ready').info });
    });
  }
  retry(cardId: string, locale: Locale) {
    const ctx = this.context; if (!ctx) return;
    const ref = this.state.cards.find(c => c.reference.card_id === cardId)?.reference;
    if (ref?.scenario_id) { ctx.submissions.delete(ref.scenario_id); ctx.cache.delete('scenario:' + ref.scenario_id); }
    this.emit({ cards: this.state.cards.map(c => c.reference.card_id === cardId ? { ...c, status: 'loading', view: undefined, error: undefined } : c) });
    this.load(ctx, cardId, locale);
  }
  preferences(update: Partial<BoardPreferences>) { this.emit({ preferences: { ...this.state.preferences, ...update } }); this.persist(); }
  focus(cardId: string | null) { this.emit({ focus: cardId, source: null }); }
  source(cardId: string | null) { this.emit({ source: cardId, focus: null }); }
  layout(cardId: string, update: Partial<Pick<CardReference, 'span' | 'variant'>>) {
    this.emit({ cards: this.state.cards.map(c => c.reference.card_id === cardId ? { ...c, reference: { ...c.reference, ...update } } : c) }); this.persist();
  }
  remove(cardId: string) {
    this.context?.slots.get(cardId)?.abort();
    this.context?.slots.delete(cardId);
    this.context?.operations.set(cardId, (this.context.operations.get(cardId) ?? 0) + 1);
    this.emit({ cards: this.state.cards.filter(c => c.reference.card_id !== cardId), focus: null, source: null }); this.persist();
  }
  restore(locale: Locale) {
    const ctx = this.context; if (!ctx) return;
    ctx.slots.forEach(slot => slot.abort());
    this.emit({ cards: this.defaults(ctx).map(reference => this.card(ctx, reference)), focus: null, source: null });
    this.persist();
    for (const card of this.state.cards) this.load(ctx, card.reference.card_id, locale);
  }
  add(view: DashboardReadView, widgetId: string) {
    const ctx = this.context; if (!ctx || this.state.cards.length >= 40) return;
    checkedView(view, ctx.api.workspace, ctx.actor);
    const widget = view.version.document_snapshot.widgets.find(w => w.widget_id === widgetId);
    if (!widget) throw localError('invalid_bindings');
    const evidence = resolveEvidence(view, widget);
    if (evidence.metric_ids.some(m => !ctx.catalog.allowed_metric_ids.includes(m))) throw localError('access_denied');
    const reference: CardReference = { card_id: 'card_' + crypto.randomUUID(), dashboard_id: view.version.dashboard_id,
      widget_id: widgetId, span: 6, variant: widget.type };
    this.emit({ cards: [...this.state.cards, { reference, status: 'ready', view }] }); this.persist();
  }
  /** Recheck without displaying cached values while authorization is in doubt. */
  revalidate(locale: Locale) {
    const ctx = this.context; if (!ctx) return;
    ctx.cache.clear();
    this.emit({ focus: null, source: null, cards: this.state.cards.map(c => ({ ...c, status: 'loading', view: undefined })) });
    for (const card of this.state.cards) this.load(ctx, card.reference.card_id, locale);
  }
}
