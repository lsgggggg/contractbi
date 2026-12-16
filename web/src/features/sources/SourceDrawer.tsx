import type { AuthorizedCatalog, DashboardReadView } from '../../api/types';
import { useEffect, useRef } from 'react';
import { displayLabel, t, type Locale } from '../../i18n/messages';

export function SourceDrawer({ view, catalog, locale, close }: {
  view: DashboardReadView; catalog: AuthorizedCatalog | null; locale: Locale; close: () => void;
}) {
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    closeButton.current?.focus();
    function key(event: KeyboardEvent) {
      if (event.key === 'Escape') close();
      if (event.key === 'Tab') { event.preventDefault(); closeButton.current?.focus(); }
    }
    document.addEventListener('keydown', key);
    return () => { document.removeEventListener('keydown', key); if (previous instanceof HTMLElement) previous.focus(); };
  }, [close]);
  return <aside className="source-drawer" role="dialog" aria-modal="true" aria-label={t(locale, 'source')}>
    <header><h2>{t(locale, 'source')}</h2><button ref={closeButton} onClick={close}>{t(locale, 'close')}</button></header>
    {!view.evidence.length && <p>{t(locale, 'sourceEmpty')}</p>}
    {view.evidence.map(e => {
      const binding = view.binding?.entries.find(entry => entry.evidence_id === e.object_id);
      const result = view.results.find(row => row.object_id === binding?.result_id);
      const column = result?.columns.find(c => c.field_id === 'value');
      const metric = catalog?.object_id === e.pins.catalog_release_id && catalog.workspace_id === e.workspace_id
        ? catalog.metrics.find(m => e.metric_ids.includes(m.metric_id) && catalog.allowed_metric_ids.includes(m.metric_id))
        : undefined;
      const quality = result?.completeness, codes = e.explanation_codes;
      return <div key={e.object_id} data-testid="source-evidence">
        <section>
          <h3>{t(locale, 'contractSummary')}</h3>
          <dl>
            <dt>{t(locale, 'metric')}</dt><dd>{displayLabel(locale, metric?.label ?? column?.label ?? '—')}</dd>
            <dt>{t(locale, 'contracts')}</dt><dd>{e.contract_ids.join(', ') || '—'}</dd>
            <dt>{t(locale, 'formula')}</dt><dd>{codes.map(code => <div key={code} title={code}>{t(locale, code)}</div>)}</dd>
            <dt>{t(locale, 'unit')}</dt><dd>{displayLabel(locale, column?.unit ?? '—')}</dd>
            <dt>{t(locale, 'nullPolicy')}</dt><dd>{codes.includes('count_rows') ? t(locale, 'countMissing')
              : codes.some(code => ['sum_confirmed_flow', 'exact_period_end', 'period_end_confirmed_stock'].includes(code))
                ? t(locale, 'propagateMissing') : '—'}</dd>
          </dl>
        </section>
        <section>
          <h3>{t(locale, 'executionTrace')}</h3>
          <dl>
            <dt>{t(locale, 'query')}</dt><dd>{e.query_id}</dd>
            <dt>{t(locale, 'dialect')}</dt><dd>{e.dialect === 'duckdb' ? 'DuckDB' : e.dialect}</dd>
            <dt>{t(locale, 'astHash')}</dt><dd><code>{e.ast_hash}</code></dd>
            <dt>{t(locale, 'snapshot')}</dt><dd>{e.pins.source_snapshot_id}</dd>
            <dt>{t(locale, 'executionCatalog')}</dt><dd>{e.pins.catalog_release_id}</dd>
            <dt>{t(locale, 'policyVersion')}</dt><dd>{e.pins.policy_version}</dd>
          </dl>
          <p className="source-redaction">{t(locale, 'redacted')}</p>
        </section>
        <section>
          <h3>{t(locale, 'dataQuality')}</h3>
          {quality && <dl>
            <dt>{t(locale, 'qualityStatus')}</dt><dd>{t(locale, quality.status)}{quality.reason_code && ' · ' + t(locale, quality.reason_code)}</dd>
            <dt>{t(locale, 'missingCells')}</dt><dd>{quality.missing_cells}</dd>
            {quality.expected_entities !== null && <><dt>{t(locale, 'coverage')}</dt>
              <dd>{quality.observed_entities ?? '—'} / {quality.expected_entities}</dd></>}
            <dt>{t(locale, 'revision')}</dt><dd>{result.data_revision}</dd>
          </dl>}
          <dl>
            <dt>{t(locale, 'current')}</dt><dd>{view.version.object_id}</dd>
            <dt>{t(locale, 'priorVersion')}</dt><dd>{view.version.parent_version_id ?? '—'}</dd>
            <dt>{t(locale, 'binding')}</dt><dd>{view.binding_revision}</dd>
          </dl>
        </section>
      </div>;
    })}
  </aside>;
}
