import { useEffect, useId, useRef } from 'react';
import type { AuthorizedCatalog } from '../../api/types';
import { t, type Locale } from '../../i18n/messages';
import type { BoardCard } from './state';
import { openFocusDialog, cancelFocusDialog } from './dialogLifecycle';
import { EvidencePanel } from './EvidencePanel';

export function SourceDialog({ card, catalog, locale, close }: {
  card: BoardCard; catalog: AuthorizedCatalog | null; locale: Locale; close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null), titleId = useId();
  useEffect(() => openFocusDialog(dialog.current!, () => {}), []);
  const view = card.view!, widget = view.version.document_snapshot.widgets.find(w => w.widget_id === card.reference.widget_id)!;
  return <dialog ref={dialog} className="board-source-drawer" data-testid="board-source-dialog" aria-labelledby={titleId}
    onCancel={event => cancelFocusDialog(event, close)} onClose={close}>
    <header className="focus-heading"><h2 id={titleId}>{t(locale, 'boardSources')}</h2><button autoFocus onClick={close}>{t(locale, 'close')}</button></header>
    <EvidencePanel view={view} widget={widget} catalog={catalog} locale={locale}/>
  </dialog>;
}
