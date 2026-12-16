import { useEffect, useId, useRef, useState } from 'react';
import type { AuthorizedCatalog } from '../../api/types';
import { DataTable, Renderer, availableVariants, type ViewVariant } from '../../renderers';
import { resolveEvidence, resolveResult } from '../../renderers/rules';
import { displayLabel, t, type Locale } from '../../i18n/messages';
import type { BoardCard } from './state';
import { openFocusDialog, cancelFocusDialog } from './dialogLifecycle';
import { EvidencePanel } from './EvidencePanel';
import { useCardExport } from './useCardExport';

export function FocusDialog({ card, catalog, locale, close, initialSource = false, changeVariant }: {
  card: BoardCard; catalog: AuthorizedCatalog | null; locale: Locale; close: () => void;
  initialSource?: boolean; changeVariant: (variant: ViewVariant) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null), titleId = useId(), [visible, setVisible] = useState(false);
  const view = card.view!, widget = view.version.document_snapshot.widgets.find(w => w.widget_id === card.reference.widget_id)!;
  const result = resolveResult(view, widget), evidence = resolveEvidence(view, widget);
  const variants = availableVariants(result, widget, evidence.explanation_codes), variant = card.reference.variant;
  const title = card.template?.title[locale] ?? displayLabel(locale, widget.title);
  const exporter = useCardExport(result, widget, variant, locale);
  useEffect(() => {
    // The renderer mounts after the native dialog participates in layout.
    return openFocusDialog(dialog.current!, () => setVisible(true));
  }, []);
  return <dialog ref={dialog} className="focus-dialog" data-testid="board-focus-dialog" aria-labelledby={titleId}
    onCancel={event => cancelFocusDialog(event, close)} onClose={close}>
    <header className="focus-heading"><div><span className="eyebrow">{t(locale, 'boardInspect')}</span><h2 id={titleId}>{title}</h2></div>
      <button autoFocus data-testid="focus-close" onClick={close}>{t(locale, 'close')}</button></header>
    <div className="focus-toolbar"><div className="variant-controls" role="group" aria-label={t(locale, 'chartType')}>
      {variants.map(v => <button key={v} data-testid={'focus-variant-' + v} aria-pressed={variant === v}
        onClick={() => changeVariant(v)}>{t(locale, v)}</button>)}
    </div><div className="actions">
      <button data-testid="focus-export-svg" disabled={exporter.pending} onClick={() => { void exporter.download('svg'); }}>{t(locale, 'exportSvg')}</button>
      <button data-testid="focus-export-png" disabled={exporter.pending} onClick={() => { void exporter.download('png'); }}>{t(locale, 'exportPng')}</button>
    </div></div>
    {exporter.failed && <p role="alert">{t(locale, 'exportFailed')}</p>}
    <div className="focus-renderer" data-testid="focus-renderer">{visible && <Renderer result={result} widget={widget} evidence={evidence}
      locale={locale} variant={variant} onInstance={exporter.onInstance}/>}</div>
    <details className="focus-exact" data-testid="focus-exact"><summary>{t(locale, 'exactData')}</summary><DataTable result={result} locale={locale}/></details>
    <details className="focus-sources" data-testid="focus-sources" open={initialSource}><summary>{t(locale, 'boardSources')}</summary>
      <EvidencePanel view={view} widget={widget} catalog={catalog} locale={locale}/></details>
  </dialog>;
}
