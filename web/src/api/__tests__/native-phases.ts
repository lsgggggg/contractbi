/// <reference types="node" />
import { stdout } from 'node:process';

/** Test-only deadlines and observations for one cold native browser invocation. */
export type NativePhase = 'startup' | 'action' | 'teardown';
export const NATIVE_BUDGETS = { startup: 120_000, action: 30_000, teardown: 30_000 } as const;
type Budgets = Readonly<Record<NativePhase, number>>;
type Cleanup = () => Promise<void>;
type NativeSubstep = 'newPage' | 'evaluate';
type MeasureSubstep = <T>(name: NativeSubstep, operation: () => Promise<T>) => Promise<T>;

export interface NativeOwnership {
  label: string;
  launch_state: 'pending' | 'started' | 'failed';
  pid: number | null;
  process_exited: boolean | null;
  kill_state: 'idle' | 'running' | 'completed' | 'failed';
  error?: string;
}
interface CleanupControl {
  isCancelled: () => boolean;
  recordOwnership: () => void;
}
interface CleanupRecord {
  state: 'idle' | 'running' | 'completed' | 'failed';
  started_at: string | null;
  ended_at: string | null;
  error?: string;
  ownership?: () => NativeOwnership;
  operation: Cleanup;
  promise?: Promise<void>;
}
interface NativeSubstepRecord {
  substep: NativeSubstep;
  phase: NativePhase;
  started_at: string;
  ended_at: string | null;
  elapsed_ms: number;
  status: 'RUNNING' | 'PASS' | 'FAIL';
  error?: string;
}
export interface NativePhaseRecord {
  phase: NativePhase;
  started_at: string;
  ended_at: string;
  elapsed_ms: number;
  budget_ms: number;
  status: 'PASS' | 'FAIL';
  error?: string;
}
export interface NativeSteps {
  startup: (budget: number, registerCleanup: (cleanup: Cleanup, ownership?: () => NativeOwnership) => CleanupControl,
    substep: MeasureSubstep) => Promise<void>;
  action: (substep: MeasureSubstep) => Promise<void>;
  teardown: () => Promise<void>;
}

const elapsed = (started: number) => Math.round((performance.now() - started) * 1000) / 1000;
const message = (cause: unknown) => cause instanceof Error ? cause.message : String(cause);
/** The same absolute deadline covers the operation and busy-event-loop late completion. */
async function until<T>(operation: () => Promise<T>, deadline: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    if (performance.now() >= deadline) throw new Error('deadline exceeded');
    const value = await Promise.race([Promise.resolve().then(operation), new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error('deadline exceeded')), Math.max(0, deadline - performance.now()));
    })]);
    if (performance.now() > deadline) throw new Error('deadline exceeded');
    return value;
  } finally { clearTimeout(timer); }
}

export async function runNativePhases(steps: NativeSteps, budgets: Budgets = NATIVE_BUDGETS) {
  const phases: NativePhaseRecord[] = [];
  const substeps: NativeSubstepRecord[] = [];
  const activeSubsteps = new Map<NativeSubstepRecord, number>();
  const cleanups: CleanupRecord[] = [];
  const failures: Error[] = [];
  let cancelled = false;
  let emitted = false;
  let cleanupStarted: number | undefined;
  let graceful: NativePhaseRecord | undefined;
  let forceWaitBudget = 0;
  const ownership = (record: CleanupRecord) => {
    try { return record.ownership?.(); }
    catch (cause) { return { ownership_error: message(cause) }; }
  };
  const cleanupObservation = () => {
    const records = cleanups.map(record => ({ state: record.state, started_at: record.started_at,
      ended_at: record.ended_at, ...(record.error ? { error: record.error } : {}), ownership: ownership(record) }));
    const completed = cleanups.every(record => record.state === 'completed') && records.every(record =>
      !record.ownership || ('process_exited' in record.ownership && record.ownership.launch_state !== 'pending'
        && record.ownership.process_exited === true));
    return { completed, status: completed ? 'CONFIRMED' : 'UNCONFIRMED',
      reason: completed ? undefined : '清理未确认', elapsed_ms: cleanupStarted === undefined ? 0 : elapsed(cleanupStarted),
      graceful, force_wait_budget_ms: forceWaitBudget, records };
  };
  const recordOwnership = () => {
    // A late launch retains its callback and publishes the eventual PID/exit result.
    // This update never overwrites the already emitted deadline FAIL.
    if (emitted) stdout.write(JSON.stringify({ event: 'native_chromium_cleanup_update',
      case_id: 'workbench.UNIT.web_native_fetch_receiver', observed_at: new Date().toISOString(),
      cleanup: cleanupObservation() }) + '\n');
  };
  const startCleanup = (record: CleanupRecord) => {
    if (record.promise) return record.promise;
    record.state = 'running'; record.started_at = new Date().toISOString();
    record.promise = Promise.resolve().then(record.operation).then(() => {
      record.state = 'completed'; record.ended_at = new Date().toISOString(); recordOwnership();
    }, cause => {
      record.state = 'failed'; record.error = message(cause);
      record.ended_at = new Date().toISOString(); recordOwnership();
    });
    return record.promise;
  };
  const terminate = () => {
    cancelled = true;
    cleanupStarted ??= performance.now();
    return Promise.all(cleanups.map(startCleanup)).then(() => undefined);
  };
  const registerCleanup = (operation: Cleanup, getOwnership?: () => NativeOwnership): CleanupControl => {
    const record: CleanupRecord = { operation, ownership: getOwnership, state: 'idle', started_at: null, ended_at: null };
    cleanups.push(record);
    if (cancelled) void startCleanup(record);
    return { isCancelled: () => cancelled, recordOwnership };
  };
  const finishSubstep = (record: NativeSubstepRecord, error?: string) => {
    const started = activeSubsteps.get(record);
    if (started === undefined) return;
    record.ended_at = new Date().toISOString(); record.elapsed_ms = elapsed(started);
    record.status = error ? 'FAIL' : 'PASS'; if (error) record.error = error;
    activeSubsteps.delete(record);
  };
  const measure = (parent: NativePhase): MeasureSubstep => async (name, operation) => {
    if (cancelled) throw new Error('native startup/action cancelled');
    const record: NativeSubstepRecord = { substep: name, phase: parent,
      started_at: new Date().toISOString(), ended_at: null, elapsed_ms: 0, status: 'RUNNING' };
    activeSubsteps.set(record, performance.now()); substeps.push(record);
    try { const value = await operation(); finishSubstep(record); return value; }
    catch (cause) { finishSubstep(record, message(cause)); throw cause; }
  };
  const phase = async (name: NativePhase, operation: (deadline: number) => Promise<void>) => {
    const started = performance.now(); const started_at = new Date().toISOString();
    const deadline = started + budgets[name]; let error: Error | undefined;
    try { await until(() => operation(deadline), deadline); }
    catch (cause) {
      void terminate();
      error = new Error(`native Chromium phase=${name} elapsed_ms=${Math.round(elapsed(started))} budget_ms=${budgets[name]}: ${message(cause)}`);
    } finally {
      for (const record of activeSubsteps.keys()) {
        if (record.phase === name) finishSubstep(record, error?.message ?? 'parent phase ended before substep completion');
      }
      phases.push({ phase: name, started_at, ended_at: new Date().toISOString(), elapsed_ms: elapsed(started),
        budget_ms: budgets[name], status: error ? 'FAIL' : 'PASS', ...(error ? { error: error.message } : {}) });
    }
    if (error) throw error;
  };
  try {
    await phase('startup', () => steps.startup(budgets.startup, registerCleanup, measure('startup')));
    await phase('action', () => steps.action(measure('action')));
  } catch (cause) { failures.push(new Error(message(cause))); }
  try {
    await phase('teardown', async deadline => {
      const started = performance.now(); const started_at = new Date().toISOString();
      const gracefulBudget = Math.min(20_000, budgets.teardown * 2 / 3);
      let gracefulError: string | undefined;
      try { await until(steps.teardown, Math.min(deadline, started + gracefulBudget)); }
      catch (cause) { gracefulError = message(cause); }
      graceful = { phase: 'teardown', started_at, ended_at: new Date().toISOString(), elapsed_ms: elapsed(started),
        budget_ms: gracefulBudget, status: gracefulError ? 'FAIL' : 'PASS', ...(gracefulError ? { error: gracefulError } : {}) };
      // Initiate even if the event loop exhausted the remaining budget. Never await
      // the same Promise outside this deadline; it remains owned in the background.
      const cleanup = terminate();
      forceWaitBudget = Math.max(0, deadline - performance.now());
      await until(() => cleanup, deadline);
      const failed = cleanups.filter(record => record.state === 'failed');
      if (failed.length) throw new Error('cleanup failed: ' + failed.map(record => record.error).join('; '));
      if (!cleanupObservation().completed) throw new Error('清理未确认; ownership retained');
      if (gracefulError) throw new Error('graceful close: ' + gracefulError);
    });
  } catch (cause) { failures.push(new Error(message(cause))); }
  // Only inspect here: a hung kill/late launch must not swallow the phase JSON.
  const cleanup = cleanupObservation();
  if (!cleanup.completed) failures.push(new Error('native Chromium phase=teardown: 清理未确认; ownership retained'));
  const observation = { event: 'native_chromium_assertions', case_id: 'workbench.UNIT.web_native_fetch_receiver',
    status: failures.length ? 'FAIL' : 'PASS', phases, substeps, cleanup };
  emitted = true;
  stdout.write(JSON.stringify(observation) + '\n');
  if (failures.length) throw new Error(failures.map(error => error.message).join('; ') + '\n' + JSON.stringify(observation));
  return observation;
}
