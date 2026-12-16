import { useState, useSyncExternalStore } from 'react';
import type { AuthorizedCatalog } from '../../api/types';
import { t, type Locale } from '../../i18n/messages';
import type { BoardController } from './loader';
import type { Density } from './storage';
import { GovernedCard } from './GovernedCard';
import { SourceDialog } from './SourceDialog';
import { FocusDialog } from './FocusDialog';

export function MegaBoard({ board, catalog, locale, edit }: { board: BoardController; catalog: AuthorizedCatalog | null; locale: Locale; edit: (id: string) => void }) {
  const state = useSyncExternalStore(board.subscribe, board.snapshot, board.snapshot), [fullscreenUnavailable, setFullscreenUnavailable] = useState(false);
  const focused = state.cards.find(c => c.reference.card_id === (state.focus ?? state.source) && c.status === 'ready');
  async function fullscreen() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else if (document.documentElement.requestFullscreen) await document.documentElement.requestFullscreen();
      else throw new Error('fullscreen_unavailable');
    } catch { board.preferences({ wide: true }); setFullscreenUnavailable(true); }
  }
  return <section className="mega-board" data-testid="overview-board" data-density={state.preferences.density} aria-labelledby="board-title">
    <header className="board-heading"><div><span className="eyebrow">{t(locale, 'boardEdition')}</span><h2 id="board-title">{t(locale, 'overviewBoard')}</h2>
      <p>{t(locale, 'boardDescription')}</p></div><button data-testid="board-restore" onClick={() => board.restore(locale)}>{t(locale, 'restoreBoard')}</button></header>
    <div className="board-toolbar" aria-label={t(locale, 'boardControls')}>
      <button data-testid="board-sidebar" aria-pressed={!state.preferences.sidebar} onClick={() => board.preferences({ sidebar: !state.preferences.sidebar })}>{t(locale, state.preferences.sidebar ? 'hideSidebar' : 'showSidebar')}</button>
      <div className="board-canvas-controls"><button data-testid="board-wide" aria-pressed={state.preferences.wide} onClick={() => board.preferences({ wide: !state.preferences.wide })}>{t(locale, 'wideCanvas')}</button>
        <button data-testid="board-fullscreen" onClick={() => { void fullscreen(); }}>{t(locale, 'fullscreen')}</button></div>
      <label className="density-control">{t(locale, 'boardDensity')}<select data-testid="board-density" aria-label={t(locale, 'boardDensity')} value={state.preferences.density}
        onChange={e => board.preferences({ density: e.target.value as Density })}>{(['compact', 'standard', 'inspect'] as const).map(d => <option key={d} value={d}>{t(locale, 'density_' + d)}</option>)}</select></label>
    </div>
    {fullscreenUnavailable && <p className="hint" role="status">{t(locale, 'fullscreenFallback')}</p>}
    <div className="board-grid" data-testid="board-grid">{state.cards.map(card => <GovernedCard key={card.reference.card_id} card={card} board={board} locale={locale} edit={edit}/>)}</div>
    {!state.cards.length && <p className="empty">{t(locale, 'boardEmpty')}</p>}
    {focused && state.source && <SourceDialog key={state.identity + ':source:' + focused.reference.card_id} card={focused} catalog={catalog} locale={locale} close={() => board.source(null)}/>}
    {focused && !state.source && <FocusDialog key={state.identity + ':' + focused.reference.card_id} card={focused} catalog={catalog} locale={locale}
      initialSource={state.source !== null} close={() => board.focus(null)} changeVariant={variant => board.layout(focused.reference.card_id, { variant })}/>}
  </section>;
}
