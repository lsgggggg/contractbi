import { test, expect, type BrowserContext, type Page, type TestInfo } from '@playwright/test';
import { readFile, rm, stat, writeFile } from 'node:fs/promises';
import type { ClarificationSet, FactSet, JobSnapshot, ResultEnvelope, TaskEvent } from '../../../web/src/api/types';

type CaseId = 'requests.clarification_options' | 'requests.sse_reconnect'
  | 'requests.live_unavailable' | 'requests.offline_label';
interface Input {
  workspace_id: string; catalog_release_id: string; session_bridge: string;
  observations_dir: string; expected_rows: ResultEnvelope['rows']; scenario_id: string;
  query_hold: string;
}
interface SSEObservation { connections: { cursor: number; job_id: string }[]; frames: TaskEvent[] }
declare global { interface Window { __openbiSSE: SSEObservation; __openbiNativeFetch: typeof fetch } }
const observations: Record<string, unknown> = {};
let input: Input;
const base = () => '/api/v1/workspaces/' + input.workspace_id;

function publicPath(url: string) {
  const pathname = new URL(url).pathname;
  return pathname.startsWith('/api/v1/') || pathname.startsWith('/health/') ? pathname : null;
}

function networkError(text: string | null) {
  // Error codes only: arbitrary browser diagnostic strings can contain URLs.
  return text?.match(/\bnet::ERR_[A-Z_]+\b/)?.[0] ?? 'request_failed';
}

async function receiverProbe(page: Page) {
  // Read-only health calls through the same native function. No production
  // transport or global fetch is replaced by this probe.
  return page.evaluate(async () => {
    const native = window.__openbiNativeFetch;
    async function observe(call: () => Promise<Response>) {
      try { return { status: (await call()).status, error: null }; }
      catch (error) {
        const name = error instanceof TypeError ? 'TypeError' : error instanceof Error ? error.name : 'UnknownError';
        const message = error instanceof Error && /illegal invocation/i.test(error.message) ? 'Illegal invocation'
          : error instanceof Error && /failed to fetch/i.test(error.message) ? 'Failed to fetch' : 'other_fetch_error';
        return { status: null, error: { name: ['TypeError', 'AbortError', 'NetworkError'].includes(name) ? name : 'Error', message } };
      }
    }
    const options: RequestInit = { credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(5000) };
    const windowCall = await observe(() => Reflect.apply(native, window, ['/health/live', options]));
    const holder = { transport: native };
    const memberCall = await observe(() => holder.transport('/health/live', { ...options, signal: AbortSignal.timeout(5000) }));
    return { pathname: '/health/live', window_call: windowCall, member_call: memberCall, global_transport_changed: false };
  });
}

async function connect(page: Page, context: BrowserContext) {
  const responses: { pathname: string; status: number }[] = [];
  const failures: { pathname: string; errorText: string }[] = [];
  const responseListener = (response: import('@playwright/test').Response) => {
    const pathname = publicPath(response.url());
    if (pathname) responses.push({ pathname, status: response.status() });
  };
  const failureListener = (request: import('@playwright/test').Request) => {
    const pathname = publicPath(request.url());
    if (pathname) failures.push({ pathname, errorText: networkError(request.failure()?.errorText ?? null) });
  };
  page.on('response', responseListener); page.on('requestfailed', failureListener);
  const connection: Record<string, unknown> = { ready: false, responses, requestfailed: failures };
  observations.connection = connection;
  try {
    const file = process.env.CONTRACTBI_REQUESTS_INPUT;
    if (!file) throw new Error('Browser test input is required');
    input = JSON.parse(await readFile(file, 'utf8'));
    const info = await stat(input.session_bridge);
    expect(info.mode & 0o077).toBe(0);
    expect(info.uid).toBe(process.getuid!());
    // The bridge was produced by the signed runtime browser_session consumer from
    // normal storage IPC credentials. No token enters an attachment, step or trace.
    const bridge = JSON.parse(await readFile(input.session_bridge, 'utf8'));
    await context.addCookies(bridge.cookies);
    await context.setExtraHTTPHeaders(bridge.headers);
    await page.goto('/');
    observations.real_browser_executed = true;
    await page.getByRole('button', { name: 'EN', exact: true }).click();
    await page.getByLabel('Workspace ID', { exact: true }).fill(input.workspace_id);
    await page.getByLabel('Catalog release ID', { exact: true }).fill(input.catalog_release_id);
    await page.getByRole('button', { name: 'Connect', exact: true }).click();
    // A real visible connection failure is conclusive; preserve the full Ready
    // success assertion without spending 45 seconds waiting after an alert.
    await expect.poll(async () => await page.getByText('Ready', { exact: true }).isVisible() ? 'ready'
      : await page.getByRole('alert').isVisible() ? 'failed' : 'pending').not.toBe('pending');
    if (await page.getByRole('alert').isVisible()) {
      const text = await page.getByRole('alert').innerText();
      connection.visible_error = /Service is not ready/i.test(text) ? 'Service is not ready. Reconnect or retry.'
        : /access denied|access is denied/i.test(text) ? 'access_denied' : 'other_visible_connection_error';
      throw new Error('real connection alert: ' + connection.visible_error);
    }
    await expect(page.getByText('Ready', { exact: true })).toBeVisible();
    await expect(page.getByLabel('One-time bootstrap token', { exact: true })).toHaveValue('');
    connection.ready = true;
  } catch (error) {
    connection.failed = true;
    if (!page.isClosed()) {
      try { connection.native_receiver_probe = await receiverProbe(page); }
      catch { connection.native_receiver_probe = { unavailable: 'page_or_browser_unavailable' }; }
    } else connection.native_receiver_probe = { unavailable: 'page_closed' };
    throw error;
  } finally {
    page.off('response', responseListener); page.off('requestfailed', failureListener);
  }
}

async function structured(page: Page, clarify = false) {
  await page.getByRole('combobox', { name: 'Output', exact: true }).selectOption('number');
  await page.getByRole('combobox', { name: 'Metric', exact: true }).selectOption(clarify ? 'm_rows' : 'm_used');
  await page.getByRole('combobox', { name: 'Operator', exact: true }).selectOption(clarify ? 'count' : 'sum');
  await page.getByRole('combobox', { name: 'Display', exact: true }).selectOption('number');
  await page.getByLabel('Timezone', { exact: true }).fill('Asia/Shanghai');
  if (!clarify) {
    await page.getByRole('combobox', { name: 'Time dimension', exact: true }).selectOption('d_day');
    await page.getByLabel('Start', { exact: true }).fill('2026-09-27');
    await page.getByLabel('End', { exact: true }).fill('2026-09-30');
    await page.getByText('Exact dimension filter', { exact: true }).click();
    await page.getByRole('combobox', { name: 'Filter dimension', exact: true }).selectOption('d_site');
    await page.getByLabel('String value', { exact: true }).fill('A');
  }
}

async function submit(page: Page) {
  const response = page.waitForResponse(r => r.url().endsWith(base() + '/requests') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Run query', exact: true }).click();
  const actual = await response;
  expect(actual.status()).toBe(202);
  const job: JobSnapshot = await actual.json();
  observations.job_id = job.object_id; observations.request_id = job.request_id;
  observations.submission = actual.request().postDataJSON();
  return job;
}

async function terminal(page: Page, job: JobSnapshot) {
  await expect.poll(async () => {
    const response = await page.request.get(base() + '/jobs/' + job.object_id);
    expect(response.status()).toBe(200);
    job = await response.json();
    observations.job = job;
    return ['completed', 'failed', 'cancelled', 'interrupted'].includes(job.state);
  }).toBeTruthy();
  return job;
}

async function numberAnswer(page: Page, job: JobSnapshot, rows: ResultEnvelope['rows']) {
  expect(job.state).toBe('completed'); expect(job.outcome).toBe('answered');
  expect(job.outputs.plan_id).toBeTruthy(); expect(job.outputs.fact_set_id).toBeTruthy();
  expect(job.outputs.result_ids).toHaveLength(1);
  expect(job.outputs.document_id).toBeNull(); expect(job.outputs.version_id).toBeNull();
  expect(job.outputs.run_binding_id).toBeNull();
  const response = await page.request.get(base() + '/results/' + job.outputs.result_ids[0]);
  expect(response.status()).toBe(200); const result: ResultEnvelope = await response.json();
  const factsResponse = await page.request.get(base() + '/facts/' + job.outputs.fact_set_id);
  expect(factsResponse.status()).toBe(200); const facts: FactSet = await factsResponse.json();
  observations.result = result; observations.facts = facts;
  expect(result.rows).toEqual(rows); expect(facts.result_id).toBe(result.object_id);
  expect(facts.facts).toHaveLength(1);
  expect(facts.facts[0].value).toBe(rows[0][0]);
  await expect(page.getByTestId('job-state')).toContainText('Completed');
  await expect(page.getByTestId('renderer-number')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Verified facts', exact: true })).toBeVisible();
  await expect(page.locator('.facts')).toContainText(String(rows[0][0]));
  await expect(page.getByRole('alert')).toHaveCount(0);
}

async function save(page: Page, info: TestInfo, id: CaseId) {
  observations.case_id = id;
  // No HAR, trace, storageState, request headers, secret inputs or console dump.
  const filename = id.replaceAll('.', '_');
  if (page.isClosed()) observations.screenshot = { available: false, reason: 'page_closed' };
  else if (input) {
    try {
      await page.screenshot({ path: input.observations_dir + '/' + filename + '.png', fullPage: true, timeout: 5000 });
      observations.screenshot = { available: true };
    } catch { observations.screenshot = { available: false, reason: 'page_or_browser_unavailable' }; }
  } else observations.screenshot = { available: false, reason: 'input_unavailable' };
  const safe = JSON.stringify(observations, null, 2);
  if (input) await writeFile(input.observations_dir + '/' + filename + '.json', safe, { mode: 0o600 });
  await info.attach('safe-observations', { body: safe, contentType: 'application/json' });
}

test.beforeEach(async ({ page }) => {
  for (const key of Object.keys(observations)) delete observations[key];
  await page.addInitScript(() => { window.__openbiNativeFetch ??= window.fetch; });
});

test('requests.clarification_options', async ({ page, context }, info) => {
  try {
    await connect(page, context);
    await structured(page, true);
    let job = await submit(page);
    await expect(page.getByTestId('job-state')).toContainText('Clarification required');
    job = await (await page.request.get(base() + '/jobs/' + job.object_id)).json();
    observations.waiting_job = job;
    expect(job.state).toBe('waiting_clarification'); expect(job.clarification_id).toBeTruthy();
    const response = await page.request.get(base() + '/jobs/' + job.object_id + '/clarifications/' + job.clarification_id);
    expect(response.status()).toBe(200); const set: ClarificationSet = await response.json();
    observations.clarification = set;
    expect(set.object_id).toBe(job.clarification_id); expect(set.request_id).toBe(job.request_id);
    expect(set.questions).toHaveLength(1); expect(set.questions[0].slot).toBe('time');
    const issued = set.questions.flatMap(q => q.options.map(o => ({ question: q.question_id, id: o.option_id, label: o.label })));
    expect(await page.locator('.clarification input[type=radio]').evaluateAll(nodes => nodes.map(n => ({
      question: (n as HTMLInputElement).name, id: (n as HTMLInputElement).value,
    })))).toEqual(issued.map(({ question, id }) => ({ question, id })));
    for (const option of issued) await expect(page.getByLabel(option.label, { exact: true })).toBeVisible();
    const answerResponse = page.waitForResponse(r => r.url().endsWith('/jobs/' + job.object_id + '/clarifications') && r.request().method() === 'POST');
    const selected = issued[0];
    await page.locator('.clarification input[type=radio]').first().check();
    await page.locator('.clarification').getByRole('button', { name: 'Clarify', exact: true }).click();
    const answered = await answerResponse; expect(answered.status()).toBe(202);
    const answer = answered.request().postDataJSON(); observations.answer = answer;
    expect(answer).toEqual({ clarification_id: set.object_id, answers: [{ question_id: selected.question, option_id: selected.id }] });
    const today = set.questions[0].options[0].value;
    observations.selected_time = today;
    // The issued today window is beyond the immutable September tiny data.
    expect(typeof today).toBe('object'); expect((today as { start: string }).start > '2026-09-30').toBeTruthy();
    job = await terminal(page, job); await numberAnswer(page, job, [[0]]);
    await expect(page.locator('.clarification')).toHaveCount(0);
  } finally { await save(page, info, 'requests.clarification_options'); }
});

test('requests.sse_reconnect', async ({ page, context }, info) => {
  // Passive observer: it invokes the original fetch unchanged and reads only a
  // clone of actual SSE bytes. No response, event or query result is supplied.
  await page.addInitScript(() => {
    window.__openbiSSE = { connections: [], frames: [] };
    const original = window.__openbiNativeFetch ?? window.fetch;
    window.__openbiNativeFetch ??= original;
    // Preserve the caller's receiver, including ApiClient member invocation.
    // Binding Window here would hide an actual production fetch defect.
    window.fetch = async function (this: unknown, ...args: Parameters<typeof fetch>) {
      const [resource, options] = args;
      const path = String(resource);
      if (!path.endsWith('/events')) return Reflect.apply(original, this, args);
      window.__openbiSSE.connections.push({ cursor: Number(new Headers(options?.headers).get('Last-Event-ID') ?? 0),
        job_id: path.split('/').at(-2)! });
      const response: Response = await Reflect.apply(original, this, args);
      const reader = response.clone().body?.getReader();
      if (reader) void (async () => {
        const decoder = new TextDecoder(); let buffer = '';
        try {
          while (true) {
            const { done, value } = await reader.read(); if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const blocks = buffer.replaceAll('\r\n', '\n').split('\n\n'); buffer = blocks.pop()!;
            for (const block of blocks) {
              if (!block.split('\n').includes('event: task')) continue;
              const raw = block.split('\n').filter(s => s.startsWith('data:')).map(s => s.slice(5).trimStart()).join('\n');
              const event = JSON.parse(raw); window.__openbiSSE.frames.push(event);
            }
          }
        } catch { /* Real disconnection is recorded by the next fetch cursor. */ }
        finally { await reader.cancel().catch(() => undefined); reader.releaseLock(); }
      })();
      return response;
    };
  });
  let hold: string | undefined;
  try {
    await connect(page, context);
    await structured(page);
    hold = input.query_hold;
    await writeFile(hold, 'wait for the physical network interruption');
    let job = await submit(page);
    await expect.poll(() => page.evaluate(() =>
      window.__openbiSSE.frames.some(event => event.state === 'running'))).toBeTruthy();
    await expect(page.getByTestId('job-state')).toContainText('Running');
    await context.setOffline(true);
    observations.physical_network_disconnect = true;
    const failed = page.waitForEvent('requestfailed', req => req.url().includes('/jobs/'));
    await rm(hold);
    hold = undefined;
    await failed;
    await context.setOffline(false);
    await expect.poll(async () => (await page.evaluate(() => window.__openbiSSE)).connections.length).toBeGreaterThan(1);
    job = await terminal(page, job); await numberAnswer(page, job, input.expected_rows);
    const actual = await page.evaluate(() => window.__openbiSSE); observations.sse = actual;
    expect(actual.connections.every(c => c.job_id === job.object_id)).toBeTruthy();
    expect(actual.connections[0].cursor).toBe(0);
    expect(actual.connections.slice(1).some(c => c.cursor > 0)).toBeTruthy();
    expect(actual.frames.every(e => e.job_id === job.object_id)).toBeTruthy();
    const unique = new Map(actual.frames.map(e => [e.seq, e]));
    expect([...unique.keys()].sort((a, b) => a - b)).toEqual(Array.from({ length: job.last_seq }, (_, i) => i + 1));
    expect(unique.get(job.last_seq)?.state).toBe('completed');
    for (const connection of actual.connections.slice(1)) expect(unique.has(connection.cursor)).toBeTruthy();
  } finally {
    if (hold) await rm(hold, { force: true });
    await context.setOffline(false).catch(() => { observations.network_restore = 'page_or_browser_unavailable'; });
    if (!page.isClosed()) observations.sse = await page.evaluate(() => window.__openbiSSE).catch(() => ({ unavailable: 'page_or_browser_unavailable' }));
    else observations.sse = { unavailable: 'page_closed' };
    await save(page, info, 'requests.sse_reconnect');
  }
});

test('requests.live_unavailable', async ({ page, context }, info) => {
  try {
    await connect(page, context);
    await page.getByRole('tab', { name: 'Natural language', exact: true }).click();
    await page.getByRole('combobox', { name: 'Output', exact: true }).selectOption('number');
    await page.getByLabel('Provider ID', { exact: true }).fill('unconfigured_provider');
    await page.getByLabel('Question', { exact: true }).fill('Show total used energy for site A.');
    const job = await terminal(page, await submit(page));
    expect(job.mode).toBe('live'); expect(job.state).toBe('failed');
    expect(job.error?.code).toBe('model_unavailable');
    expect(job.budget.attempts_reserved).toBe(0); expect(job.budget.attempts_used).toBe(0);
    expect(Object.values(job.outputs).every(v => v === null || Array.isArray(v) && v.length === 0)).toBeTruthy();
    await expect(page.getByRole('alert')).toHaveText('The model service is unavailable.');
    await expect(page.getByTestId('job-state')).toContainText('Failed');
    await expect(page.getByRole('tab', { name: 'Natural language', exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('tab', { name: 'Offline scenario', exact: true })).toHaveAttribute('aria-selected', 'false');
    await expect(page.getByTestId('renderer-number')).toHaveCount(0);
    observations.visible_live_failure = true; observations.implicit_offline_fallback = false;
  } finally { await save(page, info, 'requests.live_unavailable'); }
});

test('requests.offline_label', async ({ page, context }, info) => {
  try {
    await connect(page, context);
    const tab = page.getByRole('tab', { name: 'Offline scenario', exact: true });
    await tab.click(); await expect(tab).toHaveAttribute('aria-selected', 'true');
    await page.getByRole('combobox', { name: 'Output', exact: true }).selectOption('number');
    await page.getByLabel('Scenario ID', { exact: true }).fill(input.scenario_id);
    const job = await terminal(page, await submit(page));
    expect(job.mode).toBe('offline_scenario');
    expect(job.budget.attempts_reserved).toBe(0); expect(job.budget.attempts_used).toBe(0);
    await numberAnswer(page, job, input.expected_rows);
    await expect(tab).toBeVisible(); await expect(tab).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('tab', { name: 'Natural language', exact: true })).toHaveAttribute('aria-selected', 'false');
    observations.visible_mode_label = 'Offline scenario'; observations.selected_mode = 'offline_scenario';
  } finally { await save(page, info, 'requests.offline_label'); }
});
