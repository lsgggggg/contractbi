import type { DashboardReadView, ErrorInfo } from '../../api/types';
import type { BoardTemplate } from '../demo/showcase';
import type { BoardPreferences, CardReference } from './storage';

export type DenialReason = 'catalog_denied' | 'job_denied' | 'read_denied' | 'read_not_found';
export interface BoardCard {
  reference: CardReference;
  template?: BoardTemplate;
  status: 'loading' | 'ready' | 'denied' | 'error';
  view?: DashboardReadView;
  denial?: DenialReason;
  error?: ErrorInfo;
  jobId?: string;
}
export interface BoardState {
  identity: number;
  cards: BoardCard[];
  preferences: BoardPreferences;
  focus: string | null;
  source: string | null;
}
/** This identity is independent of any single-query operation in the workbench. */
export class IdentityEpoch {
  private value = 0;
  advance() { return ++this.value; }
  token() { return this.value; }
  accepts(value: number) { return this.value === value; }
}
