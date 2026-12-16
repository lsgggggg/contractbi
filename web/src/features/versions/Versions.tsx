import type { CursorPage } from '../../api/types';
import { t, type Locale } from '../../i18n/messages';
export function Versions({ page, locale, select, more, current }: { page: CursorPage; locale: Locale; current: () => void; select: (version: string) => void; more: () => void }) {
  return <nav className="versions" aria-label={t(locale, 'versions')}><h3>{t(locale, 'versions')}</h3>
    <button onClick={current}>{t(locale, 'current')}</button>
    {page.items.map(v => <button key={v.version_id} onClick={() => select(v.version_id)}>{v.version_id}<small>{v.created_at} · {v.change_kind}</small></button>)}
    {page.next_cursor && <button onClick={more}>{t(locale, 'more')}</button>}
  </nav>;
}
