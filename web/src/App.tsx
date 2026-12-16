import { useCallback, useEffect, useReducer, useRef, useState, useSyncExternalStore } from 'react';
import { ApiClient, ApiError, id, localError } from './api/client';
import { EventCursor, followEvents } from './api/events';
import type { AuthorizedCatalog, ClarificationSet, CursorPage, EditProposal, HealthReport, JobSnapshot, RefreshRequest, RequestSubmission, Widget } from './api/types';
import { RequestForm } from './features/requests/RequestForm';
import { PresetDemoLabel } from './features/requests/PresetDemoLabel';
import { RequestEpoch, emptyState, reduceView } from './features/requests/state';
import { Dashboard } from './features/dashboards/Dashboard';
import { SourceDrawer } from './features/sources/SourceDrawer';
import { Clarification } from './features/clarification/Clarification';
import { Versions } from './features/versions/Versions';
import { Renderer } from './renderers';
import { DemoPresets, DemoRoles } from './features/demo/DemoControls';
import { chooseActor, connectDemo, presetSubmission, readDemo, roleStorageKey,
  type DemoActor, type DemoBootstrap } from './features/demo/showcase';
import { BoardController } from './features/board/loader';
import { MegaBoard } from './features/board/MegaBoard';
import { displayLabel, t, errorText, type Locale } from './i18n/messages';

export default function App() {
  const [locale, setLocale] = useState<Locale>('zh-CN'), [workspace, setWorkspace] = useState(''), [release, setRelease] = useState('');
  const [token, setToken] = useState(''), [client, setClient] = useState<ApiClient | null>(null), [catalog, setCatalog] = useState<AuthorizedCatalog | null>(null);
  const [state, dispatch] = useReducer(reduceView, emptyState), [busy, setBusy] = useState(false), [drawer, setDrawer] = useState(false);
  const [page, setPage] = useState<CursorPage | null>(null), [dashboardId, setDashboardId] = useState('');
  const [clarification, setClarification] = useState<ClarificationSet | null>(null);
  const [runMode, setRunMode] = useState<HealthReport['mode'] | null>(null);
  const [demo, setDemo] = useState<DemoBootstrap | null>(null), [actor, setActor] = useState<DemoActor | null>(null);
  const [demoPending, setDemoPending] = useState(false), [manual, setManual] = useState(false);
  const switching = useRef(false), connectionAbort = useRef<AbortController | null>(null);
  const [board] = useState(() => {
    let storage; try { storage = window.localStorage; } catch { /* Optional preferences. */ }
    return new BoardController(storage);
  });
  const boardState = useSyncExternalStore(board.subscribe, board.snapshot, board.snapshot);
  const [viewMode, setViewMode] = useState<'board' | 'single'>('board');
  const closeSources = useCallback(() => setDrawer(false), []);
  const epoch = useRef(new RequestEpoch()), stream = useRef<AbortController | null>(null);
  useEffect(() => { document.documentElement.lang = locale; }, [locale]);
  useEffect(() => () => { epoch.current.start(); stream.current?.abort(); connectionAbort.current?.abort(); board.invalidate(); }, [board]);
  useEffect(() => {
    const probe = new AbortController(), generation = epoch.current.token();
    void new ApiClient('', '').health(probe.signal)
      .then(report => { if (!probe.signal.aborted) setRunMode(report.mode); })
      .catch(() => { /* Keep connection usable when the mode is temporarily unavailable. */ });
    void readDemo(probe.signal).then(info => {
      if (!info || probe.signal.aborted || !epoch.current.accepts(generation)) return;
      setDemo(info);
      let remembered = null;
      try { remembered = sessionStorage.getItem(roleStorageKey); } catch { /* Storage is optional. */ }
      void activateDemo(info, chooseActor(info, remembered));
    }).catch(error => { if (!probe.signal.aborted) fail(error, generation); });
    return () => probe.abort();
  }, []);
  useEffect(() => {
    if (!client || !state.view || busy) return;
    const generation = epoch.current.token(), dashboard = state.view.version.dashboard_id;
    const version = state.historical ? state.view.version.object_id : undefined;
    let alive = true;
    const revalidate = async () => {
      try {
        const view = await client.dashboard(dashboard, version);
        if (!alive || !epoch.current.accepts(generation)) return;
        if (!view.binding || view.refresh.state === 'denied') {
          setDrawer(false); board.invalidate(); dispatch({ kind: 'view', view, historical: Boolean(version) });
        }
      } catch (error) { if (alive) fail(error, generation); }
    };
    const focus = () => { if (document.visibilityState === 'visible') void revalidate(); };
    window.addEventListener('focus', focus); document.addEventListener('visibilitychange', focus);
    const timer = setInterval(focus, 30000);
    return () => { alive = false; clearInterval(timer); window.removeEventListener('focus', focus); document.removeEventListener('visibilitychange', focus); };
  }, [client, state.view?.version.object_id, state.historical, busy]);
  function begin() { stream.current?.abort(); setDrawer(false); setPage(null); setClarification(null); dispatch({ kind: 'start' }); setBusy(true); return epoch.current.start(); }
  function fail(error: unknown, generation: number, keepCatalog = false) {
    if (!epoch.current.accepts(generation)) return;
    const info = error instanceof ApiError ? error.info : localError('not_ready').info;
    dispatch({ kind: 'error', error: info }); setDrawer(false); setPage(null); setClarification(null); setBusy(false); stream.current?.abort();
    if (!keepCatalog && ['access_denied', 'stale_authorization'].includes(info.code)) { setCatalog(null); board.invalidate(); }
  }
  function resetConnection() {
    board.invalidate(); connectionAbort.current?.abort(); setViewMode('board');
    const generation = begin();
    setCatalog(null); setClient(null); setActor(null); setDashboardId(''); setToken('');
    return generation;
  }
  async function activateDemo(info: DemoBootstrap, target: DemoActor) {
    if (switching.current) return;
    switching.current = true;
    const generation = resetConnection();
    const controller = new AbortController(); connectionAbort.current = controller;
    setDemoPending(true); setManual(false);
    setWorkspace(info.workspace_id); setRelease(info.catalog_release_id);
    try {
      const { api, catalog: next } = await connectDemo(info, target, controller.signal);
      if (!epoch.current.accepts(generation)) return;
      board.activate(api, next, info, target, locale);
      setActor(target); setClient(api); setCatalog(next); setBusy(false);
      try { sessionStorage.setItem(roleStorageKey, target); } catch { /* Storage is optional. */ }
    } catch (error) {
      fail(error, generation);
    } finally {
      switching.current = false;
      if (epoch.current.accepts(generation)) setDemoPending(false);
    }
  }
  async function connect() {
    board.invalidate(); connectionAbort.current?.abort(); setViewMode('single');
    const connection = new AbortController(); connectionAbort.current = connection;
    const generation = begin(); setCatalog(null); setClient(null);
    try {
      const api = new ApiClient(workspace, ''); api.identitySignal = connection.signal;
      if (token) { const session = await api.session(token); api.csrf = session.csrf_token; setToken(''); }
      const next = await api.catalog(release);
      if (!epoch.current.accepts(generation)) return;
      if (next.workspace_id !== workspace) throw localError('invalid_contract');
      setClient(api); setCatalog(next); setBusy(false);
    } catch (error) { fail(error, generation); }
  }
  async function loadAnswered(api: ApiClient, job: JobSnapshot, generation: number) {
    const output = job.outputs;
    if (!output.plan_id || !output.result_ids.length || !output.fact_set_id ||
      job.output_mode !== 'number' && (!output.document_id || !output.version_id || !output.run_binding_id)) throw localError('invalid_contract');
    const view = output.document_id ? await api.dashboard(output.document_id) : null;
    const result = !view && output.result_ids[0] ? await api.result(output.result_ids[0]) : null;
    const facts = output.fact_set_id ? await api.facts(output.fact_set_id) : null;
    if (!epoch.current.accepts(generation)) return;
    if (view && (view.version.object_id !== output.version_id || view.binding?.binding_id !== output.run_binding_id)) throw localError('invalid_bindings');
    if (result && facts && (facts.result_id !== result.object_id || facts.workspace_id !== result.workspace_id || result.workspace_id !== api.workspace)) throw localError('invalid_bindings');
    dispatch({ kind: 'answer', view, result, facts }); setBusy(false);
  }
  async function monitor(api: ApiClient, job: JobSnapshot, generation: number) {
    if (!epoch.current.accepts(generation)) return;
    dispatch({ kind: 'job', job });
    if (job.state === 'completed' && job.outcome === 'answered') { await loadAnswered(api, job, generation); return; }
    if (job.state === 'waiting_clarification') { await loadClarification(api, job, generation); return; }
    if (['completed', 'failed', 'cancelled', 'interrupted', 'waiting_clarification'].includes(job.state)) { setBusy(false); return; }
    const controller = new AbortController(); stream.current = controller;
    const cursor = new EventCursor(job.object_id);
    await followEvents(api.path('/jobs/' + id(job.object_id) + '/events'), cursor, controller.signal, async event => {
      if (!epoch.current.accepts(generation)) return;
      if (event.error?.code === 'access_denied' || event.error?.code === 'stale_authorization') throw new ApiError(event.error);
      const current = await api.job(job.object_id, controller.signal);
      if (!epoch.current.accepts(generation)) return;
      dispatch({ kind: 'job', job: current });
      if (current.state === 'completed' && current.outcome === 'answered') { await loadAnswered(api, current, generation); controller.abort(); }
      else if (current.state === 'waiting_clarification') { await loadClarification(api, current, generation); controller.abort(); }
      else if (['completed', 'failed', 'cancelled', 'interrupted'].includes(current.state)) { setBusy(false); controller.abort(); }
    });
  }
  async function loadClarification(api: ApiClient, job: JobSnapshot, generation: number) {
    if (!job.clarification_id) throw localError('invalid_contract');
    const actual = await api.clarification(job.object_id, job.clarification_id);
    if (!epoch.current.accepts(generation)) return;
    if (actual.object_id !== job.clarification_id || actual.request_id !== job.request_id || actual.workspace_id !== api.workspace) throw localError('invalid_contract');
    setClarification(actual); setBusy(false);
  }
  async function run(operation: (api: ApiClient, key: string) => Promise<JobSnapshot>) {
    if (!client) return;
    setViewMode('single'); board.focus(null);
    const generation = begin();
    try { await monitor(client, await operation(client, crypto.randomUUID()), generation); } catch (error) { fail(error, generation); }
  }
  async function open(dashboard: string, version?: string) {
    if (!client) return; setViewMode('single'); board.focus(null); const generation = begin();
    try { const view = await client.dashboard(dashboard, version); if (epoch.current.accepts(generation)) { dispatch({ kind: 'view', view, historical: Boolean(version) }); setBusy(false); } }
    catch (error) {
      const hidden = actor !== null && error instanceof ApiError && [403, 404].includes(error.status);
      fail(hidden ? localError('access_denied') : error, generation, hidden);
    }
  }
  async function versions(more = false) {
    if (!client || !state.view) return; const generation = epoch.current.start(); stream.current?.abort();
    try { const result = await client.versions(state.view.version.dashboard_id, more ? page?.next_cursor ?? undefined : undefined);
      if (epoch.current.accepts(generation)) setPage(more && page ? { ...result, items: [...page.items, ...result.items] } : result);
    } catch (error) { fail(error, generation); }
  }
  const numberWidget: Widget = { widget_id: 'number_output', type: 'number', title: t(locale, 'number'), query_id: state.result?.query_id ?? 'query',
    bindings: [{ role: 'value', field_id: 'value' }], grid: { x: 0, y: 0, w: 12, h: 2 }, style: { color_token: 'ink', show_labels: true } };
  const persona = demo?.personas.find(item => item.actor_id === actor);
  const connectionForm = <form onSubmit={e => { e.preventDefault(); void connect(); }}>
    <label>{t(locale, 'workspace')}<input aria-label={t(locale, 'workspace')} required value={workspace} onChange={e => setWorkspace(e.target.value)}/></label><label>{t(locale, 'catalog')}<input aria-label={t(locale, 'catalog')} required value={release} onChange={e => setRelease(e.target.value)}/></label>
    <label>{t(locale, 'bootstrap')}<input aria-label={t(locale, 'bootstrap')} type="password" autoComplete="off" value={token} onChange={e => setToken(e.target.value)}/></label><button disabled={busy}>{t(locale, 'connect')}</button>
  </form>;
  const savedDashboard = client && <details className="saved-dashboard" data-testid="saved-dashboard"><summary>{t(locale, 'historyOpen')}</summary>
    {actor && <div className="board-history">{[...new Set(boardState.cards.filter(c => c.status === 'ready').map(c => c.reference.dashboard_id!))].map(identifier => {
      const card = boardState.cards.find(c => c.reference.dashboard_id === identifier)!;
      return <button key={identifier} data-testid="history-board-open" onClick={() => { void open(identifier); }}>{card.template?.title[locale] ?? displayLabel(locale, card.view!.version.document_snapshot.title)}</button>;
    })}</div>}
    <form onSubmit={e => { e.preventDefault(); void open(dashboardId); }}><label>{t(locale, 'dashboardId')}<input aria-label={t(locale, 'dashboardId')} required value={dashboardId} onChange={e => setDashboardId(e.target.value)}/></label><button disabled={busy}>{t(locale, 'historyOpen')}</button></form></details>;
  return <div className={'app-shell' + (actor && boardState.preferences.wide ? ' wide-canvas' : '') + (actor && !boardState.preferences.sidebar ? ' sidebar-collapsed' : '')}><header className="masthead"><a className="brand" href="#">Contract<span>BI</span></a>
    <div className="masthead-copy"><h1>{t(locale, 'workbench')}</h1><p>{t(locale, 'subtitle')}</p></div><div className="locale-control"><button aria-pressed={locale === 'zh-CN'} onClick={() => setLocale('zh-CN')}>中文</button><button aria-pressed={locale === 'en'} onClick={() => setLocale('en')}>EN</button></div></header>
    {demo && <DemoRoles demo={demo} actor={actor} pending={demoPending} catalog={catalog} locale={locale}
      onSelect={target => { void activateDemo(demo, target); }}/>}
    <div className="workspace"><aside className="query-rail" data-testid="query-sidebar" hidden={Boolean(actor && !boardState.preferences.sidebar)}><section className="connection">
      {demo ? <details><summary>{t(locale, 'demoAdvanced')}</summary>
        {manual ? connectionForm : <>
          <dl className="demo-identifiers"><dt>{t(locale, 'workspace')}</dt><dd>{demo.workspace_id}</dd>
            <dt>{t(locale, 'catalog')}</dt><dd>{demo.catalog_release_id}</dd></dl>
          <button type="button" disabled={demoPending} onClick={() => {
            resetConnection(); setManual(true); setBusy(false);
          }}>{t(locale, 'demoManual')}</button>
        </>}
      </details> : <><h2>{t(locale, 'connection')}</h2>{connectionForm}</>}
    </section>{catalog && <RequestForm catalog={catalog} locale={locale} busy={busy} offlineOnly={demo !== null} boardEnabled={actor !== null}
      submit={(body: RequestSubmission) => { void run((api, key) => api.submit(body, key)); }}/ >}
      {demo && persona && catalog && <DemoPresets demo={demo} busy={busy} catalog={catalog} locale={locale}
        onPreset={preset => { void run((api, key) => api.submit(presetSubmission(preset, api.workspace, locale), key)); }}/ >}
      {demo && savedDashboard}</aside>
    <main className="result-stage">
      {actor && <nav className="board-view-switch" aria-label={t(locale, 'boardViews')}>
        <button data-testid="overview-tab" aria-pressed={viewMode === 'board'} onClick={() => { setViewMode('board'); setDrawer(false); setPage(null); }}>{t(locale, 'overviewBoard')}</button>
        <button data-testid="single-view-tab" aria-pressed={viewMode === 'single'} onClick={() => { setViewMode('single'); board.focus(null); }}>{t(locale, 'singleView')}</button>
      </nav>}
      <div className="stage-header"><span className={'connection-status ' + (catalog ? 'online' : '')}>{catalog ? t(locale, 'ready') : t(locale, 'disconnected')}</span>
      {(demo || runMode) && <span data-testid="run-mode">{t(locale, !demo && runMode === 'live' ? 'runModeLive' : 'runModeOffline')}</span>}
      <PresetDemoLabel mode={state.job?.mode} hasAnswer={Boolean(state.result || state.view?.results.length)} locale={locale}/>
      {state.job && <span data-testid="job-state" data-job-id={state.job.object_id}>{t(locale, state.job.state)} · {state.job.object_id}</span>}{busy && state.job && <button onClick={() => { const job = state.job!; void run((api, key) => api.cancel(job.object_id, key)); }}>{t(locale, 'cancel')}</button>}</div>
      {actor && viewMode === 'board' && <MegaBoard board={board} catalog={catalog} locale={locale} edit={identifier => { void open(identifier); }}/ >}
      {(!actor || viewMode === 'single') && <section data-testid="single-view">
      {actor && state.view?.binding && <button className="add-to-board" data-testid="add-to-board" onClick={() => {
        board.add(state.view!, state.view!.version.document_snapshot.widgets[0].widget_id); setViewMode('board');
      }}>{t(locale, 'addToBoard')}</button>}
      {state.error && <div className="error-banner" role="alert">{errorText(locale, state.error)}</div>}
      {state.job?.state === 'waiting_clarification' && clarification && <Clarification key={clarification.object_id} set={clarification} locale={locale}
        submit={body => { const job = state.job!; void run((api, key) => api.answer(job.object_id, body, key)); }}/ >}
      {state.job?.state === 'completed' && state.job.outcome !== 'answered' && <p role="status">{t(locale, state.job.outcome ?? 'unsupported')}</p>}
      {state.view && <Dashboard key={state.view.version.object_id} view={state.view} locale={locale} historical={state.historical} busy={busy}
        editable={persona?.actions.includes('edit') ?? true} showDashboardId={Boolean(persona)}
        edit={(body: EditProposal) => { void run((api, key) => api.edit(body, key)); }} refresh={(body: RefreshRequest) => { const dashboard = state.view!.version.dashboard_id; void run((api, key) => api.refresh(dashboard, body, key)); }} sources={() => setDrawer(true)} versions={() => { void versions(); }}/ >}
      {state.result && <article className="standalone-result"><Renderer result={state.result} widget={numberWidget} locale={locale}/></article>}
      {state.facts && !demo && <section className="facts"><h3>{t(locale, 'facts')}</h3>{state.facts.facts.map(f => <p key={f.fact_id}>{String(f.value)} {displayLabel(locale, f.unit ?? '')} <small>{t(locale, f.field_id === 'value' ? 'metric' : f.field_id)}</small></p>)}</section>}
      {!state.view && !state.result && !state.job && !state.error && <div className="welcome"><span className="welcome-index">01</span><p>{t(locale, 'noResult')}</p><div className="welcome-rule"/></div>}
      {!demo && savedDashboard}
      {page && state.view && <Versions page={page} locale={locale} current={() => { void open(state.view!.version.dashboard_id); }} select={version => { void open(state.view!.version.dashboard_id, version); }} more={() => { void versions(true); }}/ >}
      </section>}
    </main></div>{drawer && state.view && <><button className="drawer-backdrop" aria-label={t(locale, 'close')} onClick={() => setDrawer(false)}/><SourceDrawer view={state.view} catalog={catalog} locale={locale} close={closeSources}/></>}
  </div>;
}
