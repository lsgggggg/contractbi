import type { AuthorizedCatalog, DashboardReadView, Widget } from '../../api/types';
import { resolveEvidence, resolveResult } from '../../renderers/rules';
import { displayLabel, t, type Locale } from '../../i18n/messages';

export function EvidencePanel({ view, widget, catalog, locale }: {
  view: DashboardReadView; widget: Widget; catalog: AuthorizedCatalog | null; locale: Locale;
}) {
  const result = resolveResult(view, widget), e = resolveEvidence(view, widget), q = result.completeness;
  const metric = catalog?.workspace_id === e.workspace_id && catalog.object_id === e.pins.catalog_release_id
    ? catalog.metrics.find(m => e.metric_ids.includes(m.metric_id) && catalog.allowed_metric_ids.includes(m.metric_id)) : undefined;
  return <section className="board-evidence" data-testid="board-source-panel" aria-label={t(locale, 'boardSources')}>
    <h3>{t(locale, 'boardSources')}</h3>
    <dl><dt>{t(locale, 'metric')}</dt><dd>{displayLabel(locale, metric?.label ?? result.columns.find(c => c.field_id === 'value')?.label ?? '')}</dd>
      <dt>{t(locale, 'contracts')}</dt><dd>{e.contract_ids.join(', ')}</dd>
      <dt>{t(locale, 'formula')}</dt><dd>{e.explanation_codes.map(code => <p key={code}>{t(locale, code)}</p>)}</dd>
      <dt>{t(locale, 'nullPolicy')}</dt><dd>{t(locale, e.explanation_codes.includes('count_rows') ? 'countMissing' : 'propagateMissing')}</dd>
      <dt>{t(locale, 'unit')}</dt><dd>{displayLabel(locale, result.columns.find(c => c.field_id === 'value')?.unit ?? '—')}</dd>
      <dt>{t(locale, 'qualityStatus')}</dt><dd>{t(locale, q.status)}</dd>
      <dt>{t(locale, 'missingCells')}</dt><dd>{q.missing_cells}</dd>
      {q.expected_entities !== null && <><dt>{t(locale, 'coverage')}</dt><dd>{q.observed_entities ?? '—'} / {q.expected_entities}</dd></>}
      <dt>{t(locale, 'dialect')}</dt><dd>DuckDB</dd>
      <dt>{t(locale, 'astHash')}</dt><dd>{e.ast_hash}</dd>
      <dt>{t(locale, 'snapshot')}</dt><dd>{e.pins.source_snapshot_id}</dd>
      <dt>{t(locale, 'policyVersion')}</dt><dd>{e.pins.policy_version}</dd>
      <dt>{t(locale, 'revision')}</dt><dd>{result.data_revision}</dd>
    </dl><p>{t(locale, 'redacted')}</p>
  </section>;
}
