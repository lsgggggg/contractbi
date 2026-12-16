import type { JobSnapshot } from '../../api/types';
import { t, type Locale } from '../../i18n/messages';

export function PresetDemoLabel({ mode, hasAnswer, locale }: {
  mode: JobSnapshot['mode'] | undefined; hasAnswer: boolean; locale: Locale;
}) {
  if (mode !== 'offline_scenario' || !hasAnswer) return null;
  return <span className="preset-demo-label" data-testid="preset-demo-label">{t(locale, 'presetDemo')}</span>;
}
