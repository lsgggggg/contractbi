import { useState } from 'react';
import type { AuthorizedCatalog, RequestProposal } from '../../api/types';
import { localError } from '../../api/client';
import { displayLabel, t, type Locale } from '../../i18n/messages';
export function catalogChoices(catalog: AuthorizedCatalog) {
  return { metrics: catalog.metrics.filter(m => catalog.allowed_metric_ids.includes(m.metric_id)),
    dimensions: catalog.dimensions.filter(d => catalog.allowed_dimension_ids.includes(d.dimension_id)) };
}
export function validateProposal(catalog: AuthorizedCatalog, proposal: RequestProposal) {
  const choices = catalogChoices(catalog);
  if (proposal.workspace_id !== catalog.workspace_id || proposal.metric_ids.some(m => !choices.metrics.some(c => c.metric_id === m)) ||
    proposal.dimension_ids.length > 2 || new Set(proposal.dimension_ids).size !== proposal.dimension_ids.length || proposal.dimension_ids.some(d => !choices.dimensions.some(c => c.dimension_id === d)) ||
    proposal.time && (!choices.dimensions.some(d => d.dimension_id === proposal.time?.field_dimension_id) || proposal.time.start > proposal.time.end)) throw localError('invalid_contract');
  if (proposal.filters.some(f => !choices.dimensions.some(d => d.dimension_id === f.dimension_id))) throw localError('invalid_contract');
  return proposal;
}
export function StructuredQuery({ catalog, locale, busy, submit }: { catalog: AuthorizedCatalog; locale: Locale; busy: boolean; submit: (proposal: RequestProposal) => void }) {
  const choices = catalogChoices(catalog), [metric, setMetric] = useState(choices.metrics[0]?.metric_id ?? '');
  const [dimensions, setDimensions] = useState<RequestProposal['dimension_ids']>([]);
  const [operator, setOperator] = useState<RequestProposal['operator']>('sum'), [display, setDisplay] = useState<RequestProposal['display']>('number');
  const [start, setStart] = useState(''), [end, setEnd] = useState(''), [timeDimension, setTimeDimension] = useState('');
  const [timezone, setTimezone] = useState('UTC'), [title, setTitle] = useState('');
  const [filter, setFilter] = useState(''), [filterValue, setFilterValue] = useState('');
  const [invalid, setInvalid] = useState(false);
  return <form onSubmit={event => {
    event.preventDefault();
    if (Boolean(start) !== Boolean(end) || Boolean(start) !== Boolean(timeDimension)) { setInvalid(true); return; }
    try { new Intl.DateTimeFormat('en', { timeZone: timezone }); } catch { setInvalid(true); return; }
    const proposal: RequestProposal = { schema_version: 'openbi/request_proposal/v1', object_id: 'proposal_' + crypto.randomUUID(), workspace_id: catalog.workspace_id,
      provenance: { origin: 'user', producer: 'openbi_web', parents: [catalog.object_id] }, intent: 'query', metric_ids: [metric], dimension_ids: dimensions,
      operator, display, time: start && end && timeDimension ? { start, end, field_dimension_id: timeDimension, timezone: timezone as NonNullable<RequestProposal['time']>['timezone'] } : null,
      filters: filter ? [{ dimension_id: filter, op: 'eq', value: { type: 'string', value: filterValue } }] : [], ...(title ? { title } : {}) };
    try { submit(validateProposal(catalog, proposal)); setInvalid(false); } catch { setInvalid(true); }
  }}>
    <label>{t(locale, 'metric')}<select aria-label={t(locale, 'metric')} value={metric} onChange={e => setMetric(e.target.value)} required>{choices.metrics.map(m => <option value={m.metric_id} key={m.metric_id}>{displayLabel(locale, m.label)}</option>)}</select></label>
    <div className="form-pair"><label>{t(locale, 'operator')}<select aria-label={t(locale, 'operator')} value={operator} onChange={e => setOperator(e.target.value as RequestProposal['operator'])}>{(['sum', 'count', 'period_end'] as const).map(o => <option key={o} value={o}>{t(locale, o)}</option>)}</select></label>
      <label>{t(locale, 'display')}<select aria-label={t(locale, 'display')} value={display} onChange={e => setDisplay(e.target.value as RequestProposal['display'])}>{(['number', 'table', 'bar', 'line'] as const).map(d => <option key={d} value={d}>{t(locale, d)}</option>)}</select></label></div>
    <fieldset><legend>{t(locale, 'dimensions')}</legend>{choices.dimensions.map(d => <label className="checkbox" key={d.dimension_id}><input type="checkbox" checked={(dimensions as string[]).includes(d.dimension_id)} disabled={!(dimensions as string[]).includes(d.dimension_id) && dimensions.length === 2}
      onChange={e => setDimensions((e.target.checked ? [...dimensions, d.dimension_id] : dimensions.filter(x => x !== d.dimension_id)) as RequestProposal['dimension_ids'])}/>{displayLabel(locale, d.label)}</label>)}</fieldset>
    <label>{t(locale, 'timeDimension')}<select aria-label={t(locale, 'timeDimension')} value={timeDimension} onChange={e => setTimeDimension(e.target.value)}><option value="">—</option>{choices.dimensions.map(d => <option key={d.dimension_id} value={d.dimension_id}>{displayLabel(locale, d.label)}</option>)}</select></label>
    <div className="form-pair"><label>{t(locale, 'start')}<input aria-label={t(locale, 'start')} type="date" value={start} onChange={e => setStart(e.target.value)}/></label><label>{t(locale, 'end')}<input aria-label={t(locale, 'end')} type="date" value={end} min={start || undefined} onChange={e => setEnd(e.target.value)}/></label></div>
    <label>{t(locale, 'timezone')}<input aria-label={t(locale, 'timezone')} value={timezone} onChange={e => setTimezone(e.target.value)} required/></label><p className="hint">{t(locale, 'timeHint')}</p>
    <details><summary>{t(locale, 'filters')}</summary><label>{t(locale, 'filterDimension')}<select aria-label={t(locale, 'filterDimension')} value={filter} onChange={e => setFilter(e.target.value)}><option value="">—</option>{choices.dimensions.map(d => <option key={d.dimension_id} value={d.dimension_id}>{displayLabel(locale, d.label)}</option>)}</select></label><label>{t(locale, 'filterValue')}<input aria-label={t(locale, 'filterValue')} value={filterValue} onChange={e => setFilterValue(e.target.value)}/></label></details>
    <label>{t(locale, 'title')}<input aria-label={t(locale, 'title')} maxLength={120} value={title} onChange={e => setTitle(e.target.value)}/></label>
    {invalid && <p role="alert">{t(locale, 'invalid_contract')}</p>}<button className="primary" disabled={busy || !metric}>{t(locale, 'ask')}</button>
  </form>;
}
