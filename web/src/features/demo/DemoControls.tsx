import type { AuthorizedCatalog } from '../../api/types';
import { t, type Locale } from '../../i18n/messages';
import type { DemoActor, DemoBootstrap, DemoPreset } from './showcase';

export function DemoRoles({ demo, actor, pending, catalog, locale, onSelect }: {
  demo: DemoBootstrap; actor: DemoActor | null; pending: boolean; catalog: AuthorizedCatalog | null;
  locale: Locale; onSelect: (actor: DemoActor) => void;
}) {
  const active = demo.personas.find(persona => persona.actor_id === actor);
  const metricCount = catalog?.allowed_metric_ids.length ?? 0;
  return <section className="demo-banner" aria-labelledby="demo-heading">
    <div><h2 id="demo-heading">{t(locale, 'demoHeading')}</h2>
      <p className="demo-scope" aria-live="polite">{active && catalog
        ? <><span>{metricCount} {t(locale, metricCount === 1 ? 'demoMetric' : 'demoMetrics')}</span>
          <span>{t(locale, active.actions.includes('edit') ? 'demoEditable' : 'demoReadOnly')}</span>
          <span>{active.sites.length ? t(locale, 'demoSite').replace('{site}', active.sites.join(locale === 'zh-CN' ? '、' : ' and ')) : t(locale, 'demoAllSites')}</span></>
        : pending ? t(locale, 'demoConnecting') : t(locale, 'demoChooseRole')}</p>
    </div>
    <div className="demo-roles" role="group" aria-label={t(locale, 'demoRole')}>
      {demo.personas.map(persona => <button key={persona.actor_id} type="button" disabled={pending}
        aria-pressed={actor === persona.actor_id} title={persona.description[locale]}
        onClick={() => onSelect(persona.actor_id)}>
        <strong>{persona.name[locale]}</strong><small>{persona.actor_id}</small>
      </button>)}
    </div>
  </section>;
}

export function DemoPresets({ demo, busy, catalog, locale, onPreset }: {
  demo: DemoBootstrap; busy: boolean; catalog: AuthorizedCatalog; locale: Locale; onPreset: (preset: DemoPreset) => void;
}) {
  return <section className="demo-presets" aria-labelledby="demo-presets">
    <header><h2 id="demo-presets">{t(locale, 'demoPresets')}</h2><span>{t(locale, 'offline')}</span></header>
    <div className="demo-preset-grid">{demo.presets.map(preset => {
      const permitted = catalog.allowed_metric_ids.includes(preset.metric_id);
      return <button key={preset.scenario_id} type="button" disabled={busy || !permitted}
        onClick={() => onPreset(preset)}>
        <strong>{preset.title[locale]}</strong>
        <small>{permitted ? preset.description[locale] : t(locale, 'demoUnavailable')}</small>
      </button>;
    })}</div>
  </section>;
}
