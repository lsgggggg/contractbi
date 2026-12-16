import { useState } from 'react';
import type { DashboardReadView, EditProposal, RefreshRequest, ResultEnvelope, Widget } from '../../api/types';
import { ApiError } from '../../api/client';
import { Renderer } from '../../renderers';
import { resolveEvidence, resolveResult, validateBindings, validateLayout } from '../../renderers/rules';
import { displayLabel, t, errorText, type Locale } from '../../i18n/messages';
import { editProposal, refreshProposal } from './edits';
export function Dashboard({ view, locale, historical, busy, edit, refresh, sources, versions, editable = true, showDashboardId = false }: {
  view: DashboardReadView; locale: Locale; historical: boolean; busy: boolean; editable?: boolean; showDashboardId?: boolean;
  edit: (body: EditProposal) => void; refresh: (body: RefreshRequest) => void; sources: () => void; versions: () => void }) {
  const doc = view.version.document_snapshot;
  const [source, setSource] = useState(''), [catalog, setCatalog] = useState('');
  try { validateLayout(doc.widgets.map(w => w.grid)); }
  catch (error) { return <p role="alert">{errorText(locale, (error as ApiError).info)}</p>; }
  return <section className="dashboard" data-testid="dashboard">
    <header className="document-heading"><div><span className="eyebrow">{historical ? t(locale, 'historical') : t(locale, 'current')}</span><h2>{displayLabel(locale, doc.title)}</h2></div>
      <div className="actions"><button onClick={sources}>{t(locale, 'source')}</button><button onClick={versions}>{t(locale, 'versions')}</button></div></header>
    <div className="document-meta">{showDashboardId && <span>{t(locale, 'dashboardId')} {view.version.dashboard_id}</span>}
      <span>{view.version.object_id}</span><span>{t(locale, 'binding')}: {view.binding_revision}</span><span>{t(locale, 'initialCatalog')}: {doc.catalog_release_id}</span></div>
    <p className={'refresh-state state-' + view.refresh.state}>{t(locale, 'refresh_' + view.refresh.state)}{view.refresh.error && ': ' + errorText(locale, view.refresh.error)}</p>
    {view.binding && <div className="dashboard-grid">{doc.widgets.map(widget => {
      let content, result: ResultEnvelope | undefined;
      try { result = resolveResult(view, widget); content = <><Renderer widget={widget} result={result} evidence={resolveEvidence(view, widget)} locale={locale}/><div className="execution-meta">{t(locale, 'snapshot')}: {result.pins.source_snapshot_id} · {t(locale, 'executionCatalog')}: {result.pins.catalog_release_id} · {t(locale, 'revision')}: {result.data_revision}</div></>; }
      catch (error) { content = <p role="alert">{errorText(locale, (error as ApiError).info)}</p>; }
      return <article className="widget" data-color={widget.style.color_token} key={widget.widget_id} style={{ gridColumn: `${widget.grid.x + 1} / span ${widget.grid.w}`, gridRow: `${widget.grid.y + 1} / span ${widget.grid.h}` }}>
        {widget.title !== doc.title && <h3>{displayLabel(locale, widget.title)}</h3>}{content}{result && editable && !historical && <WidgetEdit key={view.version.object_id} widget={widget} result={result} view={view} locale={locale} disabled={busy || view.refresh.state === 'denied'} edit={edit}/>}</article>;
    })}</div>}
    {!view.binding && <p className="empty">{t(locale, view.refresh.state === 'denied' ? 'access_denied' : 'noResult')}</p>}
    {editable && !historical && <div className="refresh-controls"><button disabled={busy} onClick={() => refresh(refreshProposal(view, { kind: 'same_snapshot' }))}>{t(locale, 'refresh')}</button>
      <details><summary>{t(locale, 'newSource')}</summary><form onSubmit={event => { event.preventDefault(); refresh(refreshProposal(view, { kind: 'new_source', source_snapshot_id: source, catalog_release_id: catalog })); }}>
        <label>{t(locale, 'newSnapshot')}<input aria-label={t(locale, 'newSnapshot')} value={source} required onChange={e => setSource(e.target.value)}/></label><label>{t(locale, 'newCatalog')}<input aria-label={t(locale, 'newCatalog')} value={catalog} required onChange={e => setCatalog(e.target.value)}/></label><button disabled={busy}>{t(locale, 'newSource')}</button>
      </form></details></div>}
  </section>;
}
function WidgetEdit({ widget, result, view, locale, disabled, edit }: { widget: Widget; result: ResultEnvelope; view: DashboardReadView; locale: Locale; disabled: boolean; edit: (body: EditProposal) => void }) {
  const [title, setTitle] = useState(widget.title), [color, setColor] = useState(widget.style.color_token), [labels, setLabels] = useState(widget.style.show_labels);
  const [display, setDisplay] = useState(widget.type);
  const axes = result.columns.filter(c => c.field_id !== 'value');
  const choices = (['bar', 'line', 'table'] as const).filter(type => {
    if (type !== 'table' && axes.length !== 1) return false;
    const bindings: Widget['bindings'] = type === 'table'
      ? result.columns.map(c => ({ role: 'detail', field_id: c.field_id }))
      : [{ role: 'x', field_id: axes[0].field_id }, { role: 'y', field_id: 'value' }];
    try { validateBindings({ ...widget, type, bindings }, result); return true; } catch { return false; }
  });
  return <details className="widget-edit"><summary>{t(locale, 'style')}</summary><form onSubmit={e => {
    e.preventDefault();
    edit(editProposal(view, widget, { kind: 'restyle', title, color_token: color, show_labels: labels,
      ...(display === 'number' || display === widget.type ? {} : { display }) }, 'edit_' + crypto.randomUUID()));
  }}>
    <label>{t(locale, 'title')}<input aria-label={t(locale, 'title')} required maxLength={120}
      value={displayLabel(locale, title)} onChange={e => setTitle(e.target.value)}/></label>
    <label>{t(locale, 'style')}<select aria-label={t(locale, 'style')} value={color} onChange={e => setColor(e.target.value as Widget['style']['color_token'])}>{(['ink', 'slate', 'blue'] as const).map(c => <option value={c} key={c}>{t(locale, c)}</option>)}</select></label>
    {choices.length > 1 && <label>{t(locale, 'chartType')}<select aria-label={t(locale, 'chartType')} value={display}
      onChange={e => setDisplay(e.target.value as Widget['type'])}>
      {choices.map(option => <option key={option} value={option}>{t(locale, option)}</option>)}
    </select></label>}
    <label className="checkbox"><input type="checkbox" checked={labels} onChange={e => setLabels(e.target.checked)}/>{t(locale, 'labels')}</label><button disabled={disabled}>{t(locale, 'save')}</button>
    <button type="button" disabled={disabled || widget.type === 'table'} onClick={() => edit(editProposal(view, widget, { kind: 'switch_table' }, 'edit_' + crypto.randomUUID()))}>{t(locale, 'switchTable')}</button>
  </form></details>;
}
