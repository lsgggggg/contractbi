import { useState } from 'react';
import type { AuthorizedCatalog, RequestProposal, RequestSubmission } from '../../api/types';
import { StructuredQuery } from '../structured_query/StructuredQuery';
import { t, type Locale } from '../../i18n/messages';
export function submission(proposal: RequestProposal, locale: Locale, output: RequestSubmission['output_mode'], objectId: string): RequestSubmission {
  return { schema_version: 'openbi/request_submission/v1', object_id: objectId, workspace_id: proposal.workspace_id,
    provenance: { origin: 'user', producer: 'openbi_web', parents: [...proposal.provenance.parents] }, locale, output_mode: output, mode: 'structured', payload: { proposal } };
}
export function RequestForm({ catalog, locale, busy, submit, offlineOnly = false, boardEnabled = false }: {
  catalog: AuthorizedCatalog; locale: Locale; busy: boolean; submit: (request: RequestSubmission) => void; offlineOnly?: boolean; boardEnabled?: boolean;
}) {
  const [mode, setMode] = useState<RequestSubmission['mode']>('structured'), [output, setOutput] = useState<RequestSubmission['output_mode']>('both');
  const [text, setText] = useState(''), [provider, setProvider] = useState('primary'), [scenario, setScenario] = useState('');
  function send(event: React.SubmitEvent) {
    event.preventDefault();
    const common = { schema_version: 'openbi/request_submission/v1' as const, object_id: 'request_' + crypto.randomUUID(), workspace_id: catalog.workspace_id,
      provenance: { origin: 'user' as const, producer: 'openbi_web', parents: [] }, locale, output_mode: output };
    if (mode === 'live') submit({ ...common, mode, payload: { provider_id: provider, text } });
    if (mode === 'offline_scenario') submit({ ...common, mode, payload: { scenario_id: scenario } });
  }
  return <section aria-label={t(locale, 'query')}><h2>{t(locale, 'query')}</h2>
    <div className="tabs" role="tablist">{(['structured', 'live', 'offline_scenario'] as const).filter(m => !offlineOnly || m !== 'live').map(m => <button role="tab" aria-selected={mode === m} key={m} disabled={busy} onClick={() => setMode(m)}>{t(locale, m === 'offline_scenario' ? 'offline' : m)}</button>)}</div>
    <label>{t(locale, 'output')}<select aria-label={t(locale, 'output')} value={output} onChange={e => setOutput(e.target.value as RequestSubmission['output_mode'])}>{(['number', 'dashboard', 'both'] as const).filter(o => !boardEnabled || o !== 'number').map(o => <option key={o} value={o}>{t(locale, o)}</option>)}</select></label>
    {mode === 'structured' ? <StructuredQuery key={catalog.object_id} catalog={catalog} locale={locale} busy={busy}
      submit={proposal => submit(submission(proposal, locale, output, 'request_' + crypto.randomUUID()))}/> : <form onSubmit={send}>
      {mode === 'live' ? <><p className="live-egress">{t(locale, 'liveEgress')}</p><label>{t(locale, 'provider')}<input aria-label={t(locale, 'provider')} required value={provider} onChange={e => setProvider(e.target.value)}/></label><label>{t(locale, 'text')}<textarea aria-label={t(locale, 'text')} required maxLength={8000} value={text} onChange={e => setText(e.target.value)}/></label></> : <label>{t(locale, 'scenario')}<input aria-label={t(locale, 'scenario')} required value={scenario} onChange={e => setScenario(e.target.value)}/></label>}
      <button className="primary" disabled={busy}>{t(locale, 'ask')}</button>
    </form>}
  </section>;
}
