import { expect, test } from 'vitest';
import { observeTerminal, requireAnsweredTerminal, terminalObservation } from '../../../../tests/support/workbench/terminal_observation';
import type { JobSnapshot } from '../types';
import { localError } from '../client';

test('workbench.DIAGNOSTIC.late_query_timeout_observed_and_failed', async () => {
  let clock = 1_000;
  const submittedAt = clock;
  const deadline = terminalObservation(submittedAt, 60_000, () => clock);
  // Submission consumed eight seconds of the same observation window.
  clock += 8_000;
  expect(deadline.budgetMs).toBe(70_000);
  expect(deadline.remaining()).toBe(62_000);
  const states: JobSnapshot['state'][] = [];
  const terminal: Pick<JobSnapshot, 'state' | 'outcome' | 'error'> = {
    state: 'failed', outcome: null,
    error: { ...localError('query_timeout').info, retryable: false }
  };
  const job = await observeTerminal({
    remaining: deadline.remaining,
    read: async () => clock - submittedAt >= 60_833 ? terminal : { ...terminal, state: 'running' },
    observed: async value => { states.push(value.state); },
    sleep: async ms => { clock += ms; }
  });
  expect(clock - submittedAt).toBeGreaterThan(60_000);
  expect(clock - submittedAt).toBeLessThan(70_000);
  expect(states.at(-1)).toBe('failed');
  expect(job).toBe(terminal);
  // Observing the terminal error is not positive-query success.
  expect(() => requireAnsweredTerminal(job)).toThrow('error=query_timeout');
  clock = submittedAt + 70_000;
  let reads = 0;
  await expect(observeTerminal({ remaining: deadline.remaining,
    read: async () => { reads++; return terminal; }, observed: async () => {} })).rejects.toThrow('deadline exhausted');
  expect(reads).toBe(0);
});
