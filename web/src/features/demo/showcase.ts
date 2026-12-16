import { ApiClient, ApiError, localError } from '../../api/client';
import type { RequestSubmission, SessionView } from '../../api/types';
import type { Locale } from '../../i18n/messages';

export type DemoActor = 'demo_editor' | 'demo_analyst';
export type Localized = Record<Locale, string>;

export interface DemoPersona {
  actor_id: DemoActor;
  name: Localized;
  description: Localized;
  actions: ('query' | 'read' | 'edit')[];
  metric_ids: string[];
  sites: string[];
}

export interface DemoPreset {
  scenario_id: string;
  mode: 'offline_scenario';
  metric_id: string;
  title: Localized;
  description: Localized;
}

export interface BoardTemplate {
  card_id: string; scenario_id: string; metric_id: string;
  span: { w: number }; default_variant: import('../../renderers/variants').ViewVariant;
  title: Localized; subtitle: Localized;
}

export interface DemoBootstrap {
  enabled: true;
  mode: 'offline';
  workspace_id: string;
  catalog_release_id: string;
  default_actor_id: DemoActor;
  personas: DemoPersona[];
  presets: DemoPreset[];
  default_board?: BoardTemplate[];
}

type DemoSession = Omit<SessionView, 'identity_mode'> & { identity_mode: 'synthetic_demo' };

export async function readDemo(signal?: AbortSignal): Promise<DemoBootstrap | null> {
  try {
    return await new ApiClient('', '').read<DemoBootstrap>('/api/v1/demo/bootstrap', signal);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function chooseActor(demo: DemoBootstrap, remembered: string | null): DemoActor {
  return demo.personas.find(persona => persona.actor_id === remembered)?.actor_id ?? demo.default_actor_id;
}

export async function connectDemo(demo: DemoBootstrap, actor: DemoActor, signal?: AbortSignal) {
  const api = new ApiClient(demo.workspace_id, '');
  api.identitySignal = signal;
  const session = await api.send<DemoSession>('/api/v1/demo/session', { actor_id: actor }, undefined, signal);
  if (session.actor_id !== actor || session.workspace_id !== demo.workspace_id ||
      session.identity_mode !== 'synthetic_demo' || !session.csrf_token) throw localError('invalid_contract');
  api.csrf = session.csrf_token;
  const catalog = await api.catalog(demo.catalog_release_id, signal);
  if (catalog.workspace_id !== demo.workspace_id || catalog.object_id !== demo.catalog_release_id)
    throw localError('invalid_contract');
  return { api, catalog };
}

export function presetSubmission(preset: DemoPreset, workspace: string, locale: Locale): RequestSubmission {
  return {
    schema_version: 'openbi/request_submission/v1', object_id: 'request_' + crypto.randomUUID(), workspace_id: workspace,
    provenance: { origin: 'user', producer: 'openbi_web', parents: [] },
    locale, output_mode: 'dashboard', mode: preset.mode, payload: { scenario_id: preset.scenario_id },
  };
}

export const roleStorageKey = 'contractbi.demo.actor';
