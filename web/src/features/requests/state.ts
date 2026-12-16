import type { DashboardReadView, ErrorInfo, FactSet, JobSnapshot, ResultEnvelope } from '../../api/types';
export interface ViewState {
  job: JobSnapshot | null; view: DashboardReadView | null; result: ResultEnvelope | null;
  facts: FactSet | null; error: ErrorInfo | null; historical: boolean;
}
export const emptyState: ViewState = { job: null, view: null, result: null, facts: null, error: null, historical: false };
export type Action = { kind: 'start' } | { kind: 'error'; error: ErrorInfo } | { kind: 'job'; job: JobSnapshot }
  | { kind: 'answer'; view: DashboardReadView | null; result: ResultEnvelope | null; facts: FactSet | null }
  | { kind: 'view'; view: DashboardReadView; historical: boolean };
export function reduceView(state: ViewState, action: Action): ViewState {
  if (action.kind === 'start') return { ...emptyState };
  if (action.kind === 'error') return { ...emptyState, error: action.error };
  if (action.kind === 'view') return { ...emptyState, view: action.view, historical: action.historical };
  if (action.kind === 'answer') return { ...state, view: action.view, result: action.result, facts: action.facts, error: null };
  if (action.job.state === 'failed' || action.job.state === 'cancelled' || action.job.state === 'interrupted' ||
    action.job.state === 'completed' && action.job.outcome !== 'answered') return { ...emptyState, job: action.job, error: action.job.error };
  return { ...state, job: action.job };
}
export class RequestEpoch {
  private current = 0;
  start() { return ++this.current; }
  token() { return this.current; }
  accepts(epoch: number) { return epoch === this.current; }
}
