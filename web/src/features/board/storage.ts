import { VIEW_VARIANTS, type ViewVariant } from '../../renderers/variants';

export type Density = 'compact' | 'standard' | 'inspect';
export interface CardReference {
  card_id: string;
  dashboard_id?: string;
  widget_id?: string;
  scenario_id?: string;
  span: number;
  variant: ViewVariant;
}
export interface BoardPreferences { density: Density; sidebar: boolean; wide: boolean }
export interface SavedBoard { cards: CardReference[]; preferences: BoardPreferences }
export interface StorageLike { getItem(key: string): string | null; setItem(key: string, value: string): void }
export const defaultPreferences: BoardPreferences = { density: 'standard', sidebar: true, wide: false };
export function boardStorageKey(origin: string, workspace: string, actor: string) {
  return ['contractbi', origin, workspace, actor, 'board_schema_v1'].map(encodeURIComponent).join(':');
}
const identifier = (v: unknown): v is string => typeof v === 'string' && /^[a-z][a-z0-9_-]{0,63}$/.test(v);
export function referenceOnly(value: CardReference): CardReference {
  return { card_id: value.card_id, ...(value.dashboard_id ? { dashboard_id: value.dashboard_id } : {}),
    ...(value.widget_id ? { widget_id: value.widget_id } : {}), ...(value.scenario_id ? { scenario_id: value.scenario_id } : {}),
    span: value.span, variant: value.variant };
}
export function readBoard(storage: StorageLike | undefined, key: string): SavedBoard | null {
  try {
    const raw = storage?.getItem(key);
    if (!raw || raw.length > 30000) return null;
    const value = JSON.parse(raw);
    if (!value || !Array.isArray(value.cards) || value.cards.length > 40) return null;
    const cards: CardReference[] = [], seen = new Set<string>();
    for (const c of value.cards) {
      if (!c || !identifier(c.card_id) || seen.has(c.card_id) || ![4, 5, 6, 7, 12].includes(c.span) ||
        !VIEW_VARIANTS.includes(c.variant) || ![c.dashboard_id, c.widget_id, c.scenario_id].every(v => v === undefined || identifier(v)) ||
        (!c.dashboard_id && !c.scenario_id) || (c.dashboard_id && !c.widget_id)) return null;
      seen.add(c.card_id); cards.push(referenceOnly(c));
    }
    const p = value.preferences;
    return { cards, preferences: { density: ['compact', 'standard', 'inspect'].includes(p?.density) ? p.density : 'standard',
      sidebar: typeof p?.sidebar === 'boolean' ? p.sidebar : true, wide: typeof p?.wide === 'boolean' ? p.wide : false } };
  } catch { return null; }
}
export function saveBoard(storage: StorageLike | undefined, key: string, value: SavedBoard) {
  try {
    // Explicit projection: never serialize a runtime card, response, credential, or source body.
    storage?.setItem(key, JSON.stringify({ cards: value.cards.map(referenceOnly), preferences: {
      density: value.preferences.density, sidebar: value.preferences.sidebar, wide: value.preferences.wide } }));
  } catch { /* The board also works with storage disabled or full. */ }
}
