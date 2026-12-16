import { useRef } from 'react';
import { ApiError } from '../../api/client';
import { Renderer, availableVariants, type ViewVariant } from '../../renderers';
import { resolveEvidence, resolveResult } from '../../renderers/rules';
import { displayLabel, errorText, t, type Locale } from '../../i18n/messages';
import type { BoardCard } from './state';
import type { BoardController } from './loader';
import { useCardExport } from './useCardExport';

export function GovernedCard({ card, board, locale, edit }: { card: BoardCard; board: BoardController; locale: Locale; edit: (id: string) => void }) {
  const title = card.template?.title[locale] ?? (card.view ? displayLabel(locale, card.view.version.document_snapshot.title) : t(locale, 'dashboard'));
  return <article className="governed-card" data-testid={'board-card-' + card.reference.card_id} data-status={card.status}
    data-span={card.reference.span} data-job-id={card.jobId} style={{ gridColumn: `span ${card.reference.span}` }}>
    {card.status === 'ready' && card.view ? <ReadyCard card={card} title={title} board={board} locale={locale} edit={edit}/> : <>
      <header className="card-heading"><h3>{title}</h3><button data-testid="card-remove" onClick={() => board.remove(card.reference.card_id)}>{t(locale, 'removeCard')}</button></header>
      <div className="card-placeholder" role="status" data-testid={card.status === 'denied' ? 'board-locked-card' : 'board-card-status'}>
        {card.status === 'denied' ? <><span className="lock-mark" aria-hidden="true">▣</span><strong>{t(locale, 'restrictedCard')}</strong><p>{t(locale, card.denial ?? 'read_denied')}</p></> :
          card.status === 'error' ? <><p>{card.error ? errorText(locale, card.error) : t(locale, 'error')}</p><button onClick={() => board.retry(card.reference.card_id, locale)}>{t(locale, 'retryCard')}</button></> :
            <><span className="loading-rule"/><p>{t(locale, 'loadingCard')}</p></>}
      </div>
    </>}
  </article>;
}
function ReadyCard({ card, title, board, locale, edit }: { card: BoardCard; title: string; board: BoardController; locale: Locale; edit: (id: string) => void }) {
  const view = card.view!, widget = view.version.document_snapshot.widgets.find(w => w.widget_id === card.reference.widget_id)!;
  let result, evidence;
  try { result = resolveResult(view, widget); evidence = resolveEvidence(view, widget); }
  catch (error) { return <p role="alert">{errorText(locale, (error as ApiError).info)}</p>; }
  return <CardContent card={card} title={title} board={board} locale={locale} edit={edit} result={result} evidence={evidence} widget={widget}/>;
}
function CardContent({ card, title, board, locale, edit, result, evidence, widget }: {
  card: BoardCard; title: string; board: BoardController; locale: Locale; edit: (id: string) => void;
  result: ReturnType<typeof resolveResult>; evidence: ReturnType<typeof resolveEvidence>;
  widget: NonNullable<BoardCard['view']>['version']['document_snapshot']['widgets'][number];
}) {
  const menu = useRef<HTMLDetailsElement>(null), { card_id, variant, span } = card.reference;
  const exporter = useCardExport(result, widget, variant, locale), choices = availableVariants(result, widget, evidence.explanation_codes);
  const action = (fn: () => void) => { if (menu.current) menu.current.open = false; fn(); };
  return <><header className="card-heading"><h3>{title}</h3><div className="card-tools">
    <span className={'card-badge quality-' + result.completeness.status}>{t(locale, result.completeness.status)}
      {result.completeness.missing_cells > 0 && ` · ${result.completeness.missing_cells} ${t(locale, 'missingCells')}`}</span>
    <button data-testid="card-focus" onClick={() => board.focus(card_id)}>{t(locale, 'focusCard')}</button>
    <details ref={menu} className="card-menu" data-testid="card-menu" onKeyDown={e => {
      if (e.key === 'Escape') { e.preventDefault(); menu.current!.open = false; menu.current?.querySelector('summary')?.focus(); }
    }}><summary aria-label={t(locale, 'cardMore')}>{t(locale, 'cardMore')}</summary><div className="card-menu-items">
      <label>{t(locale, 'chartType')}<select aria-label={t(locale, 'chartType')} value={variant} onChange={e => action(() => board.layout(card_id, { variant: e.target.value as ViewVariant }))}>
        {choices.map(v => <option key={v} value={v}>{t(locale, v)}</option>)}</select></label>
      <button data-testid="card-width" onClick={() => action(() => board.layout(card_id, { span: span === 12 ? 6 : 12 }))}>{t(locale, span === 12 ? 'halfWidth' : 'fullWidth')}</button>
      <button data-testid="card-sources" onClick={() => action(() => board.source(card_id))}>{t(locale, 'boardSources')}</button>
      <button data-testid="card-export-svg" disabled={exporter.pending} onClick={() => { action(() => { void exporter.download('svg'); }); }}>{t(locale, 'exportSvg')}</button>
      <button data-testid="card-export-png" disabled={exporter.pending} onClick={() => { action(() => { void exporter.download('png'); }); }}>{t(locale, 'exportPng')}</button>
      <button data-testid="card-edit" onClick={() => action(() => edit(viewId(card)))}>{t(locale, 'cardEdit')}</button>
      <button data-testid="card-remove" onClick={() => action(() => board.remove(card_id))}>{t(locale, 'removeCard')}</button>
    </div></details></div></header>
    {card.template && <p className="card-subtitle">{card.template.subtitle[locale]}</p>}
    {exporter.failed && <p role="alert">{t(locale, 'exportFailed')}</p>}
    <div className="card-renderer"><Renderer result={result} widget={widget} evidence={evidence} variant={variant} locale={locale} onInstance={exporter.onInstance}/></div>
  </>;
}
const viewId = (card: BoardCard) => card.reference.dashboard_id!;
