import { useState } from 'react';
import type { ClarificationAnswer, ClarificationSet } from '../../api/types';
import { localError } from '../../api/client';
import { t, type Locale } from '../../i18n/messages';
export function answerOptions(set: ClarificationSet, selections: Record<string, string>, now: number): ClarificationAnswer {
  if (Date.parse(set.expires_at) <= now || !Number.isFinite(Date.parse(set.expires_at))) throw localError('clarification_required');
  const answers = set.questions.map(q => {
    const option = selections[q.question_id];
    if (!q.options.some(o => o.option_id === option)) throw localError('invalid_contract');
    return { question_id: q.question_id, option_id: option };
  });
  return { clarification_id: set.object_id, answers };
}
export function Clarification({ set, locale, submit }: { set: ClarificationSet; locale: Locale; submit: (answer: ClarificationAnswer) => void }) {
  const [selections, choose] = useState<Record<string, string>>({}), [invalid, markInvalid] = useState(false);
  return <form className="clarification" onSubmit={event => {
    event.preventDefault(); try { submit(answerOptions(set, selections, Date.now())); } catch { markInvalid(true); }
  }}><h2>{t(locale, 'clarify')}</h2><p>{t(locale, 'expiry')}: {set.expires_at}</p>
    {set.questions.map(q => <fieldset key={q.question_id}><legend>{t(locale, q.slot === 'time' ? 'timeDimension' : q.slot)}</legend>
      {q.options.map(o => <label className="radio" key={o.option_id}><input type="radio" name={q.question_id} value={o.option_id}
        onChange={() => choose({ ...selections, [q.question_id]: o.option_id })}/>{o.label}</label>)}
    </fieldset>)}{invalid && <p role="alert">{t(locale, 'invalidChoice')}</p>}<button className="primary">{t(locale, 'clarify')}</button></form>;
}
