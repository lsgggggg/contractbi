import type { JobSnapshot } from '../../../web/src/api/types';

export const terminalAllowanceMs = 10_000;

/** One monotonic deadline, including submission; it never extends a query. */
export function terminalObservation(submittedAtMs: number, queryBudgetMs: number,
  now: () => number = () => performance.now()) {
  const budgetMs = queryBudgetMs + terminalAllowanceMs;
  return { budgetMs, remaining: () => Math.max(0, submittedAtMs + budgetMs - now()) };
}

export async function observeTerminal<T extends Pick<JobSnapshot, 'state'>>(options: {
  remaining: () => number;
  read: (remainingMs: number) => Promise<T>;
  observed: (value: T) => Promise<void>;
  sleep?: (ms: number) => Promise<void>;
}): Promise<T> {
  const sleep = options.sleep ?? (ms => new Promise(resolve => setTimeout(resolve, ms)));
  while (options.remaining() > 0) {
    const value = await options.read(options.remaining());
    await options.observed(value);
    if (['completed', 'failed', 'cancelled', 'interrupted'].includes(value.state)) return value;
    await sleep(Math.min(250, options.remaining()));
  }
  throw new Error('Terminal observation deadline exhausted; query was not renewed or retried.');
}

export function requireAnsweredTerminal(job: Pick<JobSnapshot, 'state' | 'outcome' | 'error'>): void {
  if (job.state !== 'completed' || job.outcome !== 'answered') {
    throw new Error(`Positive query failed: state=${job.state}, outcome=${job.outcome}, error=${job.error?.code ?? 'none'}`);
  }
}
