// Real browser workflows. Only the owning Python harness starts/stops the native service.
import { test, expect, type Page } from '@playwright/test';
import { appendFile, readFile, writeFile, mkdir, rename } from 'node:fs/promises';
import path from 'node:path';
import { observeTerminal, requireAnsweredTerminal, terminalAllowanceMs, terminalObservation } from '../../support/workbench/terminal_observation';
import type { AuthorizedCatalog, RequestProposal, ResultEnvelope, DashboardReadView, JobSnapshot, FactSet } from '../../../web/src/api/types';
interface Oracle { proposal: RequestProposal; expected_rows: ResultEnvelope['rows']; expected_columns?: ResultEnvelope['columns']; completeness?: ResultEnvelope['completeness']; cell_quality?: ResultEnvelope['cell_quality'] }
interface Input { workspace_id: string; catalog_release_id: string; oracle: Oracle; extras: Record<string, Oracle> }
const registered = ['number','table','bar','line','output_number','output_dashboard','output_both','edit_style_table','source_drawer','refresh_view_restart','renamed_nonenergy','mobile_bilingual'];
const root = process.env.CONTRACTBI_WORKBENCH_ARTIFACTS!;
const control = process.env.CONTRACTBI_WORKBENCH_CONTROL!;
const positiveQueryBudgetMs = Number(process.env.CONTRACTBI_QUERY_BUDGET_MS);
const terminalWaitMs = positiveQueryBudgetMs + terminalAllowanceMs;
async function nativeAction(action: 'count' | 'restart' | 'revoke' | 'capture', workspace: string, caseId?: string, reason?: string) {
  const id = crypto.randomUUID(), request = path.join(control, id + '.request.json'), reply = path.join(control, id + '.reply.json');
  await writeFile(request + '.staging', JSON.stringify({ action, workspace_id: workspace, case_id: caseId, reason }));
  await rename(request + '.staging', request);
  await expect.poll(async () => { try { return JSON.parse(await readFile(reply, 'utf8')); } catch { return null; } }, { timeout: 90_000 }).not.toBeNull();
  const value = JSON.parse(await readFile(reply, 'utf8')); expect(value.error).toBeUndefined(); return value;
}
test.describe('Native workbench', () => {
  for (const name of registered) test('workbench.' + name, async ({ page, context, baseURL }, info) => {
    // Three sequential positive waits need a fixed UI/read allowance as well.
    // This is allocated once at entry; fault waits and query deadlines are unchanged.
    const caseTimeoutMs = name === 'number' ? 240_000 : 180_000;
    test.setTimeout(caseTimeoutMs);
    page.setDefaultTimeout(30_000);
    const caseId = 'workbench.' + name;
    expect(positiveQueryBudgetMs).toBe(60_000);
    const input: Input = JSON.parse(await readFile(process.env.CONTRACTBI_WORKBENCH_INPUTS!, 'utf8'))[caseId];
    expect(input).toBeDefined();
    const session = JSON.parse(await readFile(process.env.CONTRACTBI_WORKBENCH_SESSION!, 'utf8'))[input.workspace_id];
    await context.addCookies(session.cookies); await context.setExtraHTTPHeaders(session.headers);
    const folder = path.join(root, caseId); await mkdir(folder, { recursive: true });
    const errors: {kind: string; message: string}[] = [], responses: unknown[] = [], ids: unknown[] = [];
    const attempts: {request_id: string; job_id: string; state: string; observed_at: string; submitted_at: string; terminal_elapsed_ms?: number; error_code?: string}[] = [];
    let executionEvidence: unknown;
    let status = 'FAIL', failure = '', catalog: AuthorizedCatalog;
    let permissionChanged = false;
    page.on('pageerror', error => errors.push({ kind: 'pageerror', message: error.message }));
    page.on('console', message => {
      if (message.type() !== 'error') return;
      if (message.location().url === new URL('/api/v1/demo/bootstrap', baseURL).href &&
          message.text() === 'Failed to load resource: the server responded with a status of 404 (Not Found)') return;
      errors.push({ kind: 'console', message: message.text() });
    });
    const pending = new Set<Promise<void>>();
    page.on('response', response => {
      const url = new URL(response.url());
      if (!url.pathname.startsWith('/api/') || url.pathname.endsWith('/events')) return;
      const task = (async () => { try { responses.push({ path: url.pathname, status: response.status(), observed_at: new Date().toISOString(), body: await response.json() }); } catch {} })();
      pending.add(task); void task.finally(() => pending.delete(task));
    });
    const progress = async (step: string) => {
      const event = { step, time: new Date().toISOString(), failure, errors, ids, attempts, responses };
      await appendFile(path.join(folder, 'lifecycle.jsonl'), JSON.stringify(event) + '\n');
      await writeFile(path.join(folder, 'progress.json'), JSON.stringify(event));
    };
    await context.tracing.start({ screenshots: true, snapshots: false, sources: false });
    async function get<T>(suffix: string, timeout?: number): Promise<T> {
      const response = await page.request.get('/api/v1/workspaces/' + input.workspace_id + suffix, { timeout });
      expect(response.ok()).toBeTruthy(); const body = await response.json(); responses.push({ path: suffix, status: response.status(), observed_at: new Date().toISOString(), body }); return body;
    }
    async function connect(target: Page) {
      await progress('connect'); await target.goto('/'); await target.getByRole('button', { name: 'EN', exact: true }).click();
      await target.getByLabel('Workspace ID', { exact: true }).fill(input.workspace_id);
      await target.getByLabel('Catalog release ID', { exact: true }).fill(input.catalog_release_id);
      await target.getByRole('button', { name: 'Connect', exact: true }).click();
      await expect(target.getByText('Ready', { exact: true })).toBeVisible({ timeout: 30_000 });
      catalog = await get<AuthorizedCatalog>('/catalog/releases/' + input.catalog_release_id);
    }
    async function query(oracle: Oracle, output: 'number' | 'dashboard' | 'both' = 'both') {
      await progress('query-fill'); const proposal = oracle.proposal;
      await page.getByLabel('Metric', { exact: true }).selectOption(proposal.metric_ids[0]);
      await page.getByLabel('Operator', { exact: true }).selectOption(proposal.operator);
      await page.getByLabel('Display', { exact: true }).selectOption(proposal.display);
      await page.getByLabel('Output', { exact: true }).selectOption(output);
      for (const dimension of catalog.dimensions) await page.getByRole('checkbox', { name: dimension.label, exact: true }).setChecked(proposal.dimension_ids.some(id => id === dimension.dimension_id));
      await page.getByLabel('Time dimension', { exact: true }).selectOption(proposal.time?.field_dimension_id ?? '');
      await page.getByLabel('Start', { exact: true }).fill(proposal.time?.start ?? '');
      await page.getByLabel('End', { exact: true }).fill(proposal.time?.end ?? '');
      await page.getByLabel('Timezone', { exact: true }).fill(proposal.time?.timezone ?? 'UTC');
      const filterDetails = page.locator('details').filter({ has: page.getByText('Exact dimension filter', { exact: true }) });
      if (await filterDetails.getAttribute('open') === null) await page.getByText('Exact dimension filter', { exact: true }).click();
      await page.getByLabel('Filter dimension', { exact: true }).selectOption(proposal.filters[0]?.dimension_id ?? '');
      const filter = proposal.filters[0];
      expect(!filter || filter.op === 'eq').toBeTruthy();
      await page.getByLabel('String value', { exact: true }).fill(String(filter?.op === 'eq' ? filter.value.value : ''));
      const submittedAt = performance.now(), submittedAtUtc = new Date().toISOString();
      const observation = terminalObservation(submittedAt, positiveQueryBudgetMs);
      const submitted = page.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/requests'), { timeout: observation.remaining() });
      await page.getByRole('button', { name: 'Run query', exact: true }).click({ timeout: observation.remaining() });
      await progress('submitted'); const response = await submitted; expect(response.status()).toBe(202);
      const request = response.request().postDataJSON(); expect(request.output_mode).toBe(output);
      expect(request.provenance.parents).toEqual([input.catalog_release_id]);
      expect(request.payload.proposal.provenance.parents).toEqual([input.catalog_release_id]);
      for (const key of ['metric_ids','dimension_ids','time','filters','operator','display'] as const) expect(request.payload.proposal[key]).toEqual(proposal[key]);
      let job: JobSnapshot = await response.json();
      const attempt: typeof attempts[number] = { request_id: job.request_id, job_id: job.object_id, state: job.state, observed_at: new Date().toISOString(), submitted_at: submittedAtUtc };
      attempts.push(attempt); await progress('job-accepted');
      job = await observeTerminal({ remaining: observation.remaining,
        read: remaining => get<JobSnapshot>('/jobs/' + job.object_id, remaining),
        observed: async value => {
          attempt.state = value.state; attempt.observed_at = new Date().toISOString();
          if (value.error) attempt.error_code = value.error.code;
          await progress('job-observed');
        }
      });
      attempt.terminal_elapsed_ms = performance.now() - submittedAt;
      await progress('job-terminal');
      requireAnsweredTerminal(job);
      expect(job.state).toBe('completed');
      expect(job.outcome).toBe('answered'); expect(job.output_mode).toBe(output);
      const result = await get<ResultEnvelope>('/results/' + job.outputs.result_ids[0]);
      expect(result.rows).toEqual(oracle.expected_rows);
      if (oracle.expected_columns) expect(result.columns).toEqual(oracle.expected_columns);
      if (oracle.completeness) expect(result.completeness).toEqual(oracle.completeness);
      if (oracle.cell_quality) expect(result.cell_quality).toEqual(oracle.cell_quality);
      const facts = await get<FactSet>('/facts/' + job.outputs.fact_set_id);
      expect(facts.result_id).toBe(result.object_id);
      await progress('execution-count'); const execution = await nativeAction('count', input.workspace_id);
      expect(execution.execution_ids).toContain(result.execution_id);
      expect(result.query_id).toBeTruthy(); expect(result.pins.catalog_release_id).toBe(input.catalog_release_id);
      await progress('read-view'); const view = job.outputs.document_id ? await get<DashboardReadView>('/dashboards/' + job.outputs.document_id) : null;
      if (view) {
        expect(view.version.object_id).toBe(job.outputs.version_id); expect(view.binding?.binding_id).toBe(job.outputs.run_binding_id);
        expect(view.results[0].object_id).toBe(result.object_id); expect(view.version.document_snapshot.widgets[0].query_id).toBe(result.query_id);
        await expect(page.getByTestId('dashboard')).toBeVisible();
      } else {
        expect(job.outputs.version_id).toBeNull(); expect(job.outputs.run_binding_id).toBeNull();
        await expect(page.getByTestId('dashboard')).toHaveCount(0);
      }
      await expect(page.getByTestId('renderer-' + (output === 'number' ? 'number' : proposal.display))).toBeVisible();
      await expect(page.getByTestId('preset-demo-label')).toHaveCount(0);
      ids.push({ request_id: job.request_id, job_id: job.object_id, version_id: job.outputs.version_id, binding_id: job.outputs.run_binding_id,
        query_id: result.query_id, result_id: result.object_id, execution_id: result.execution_id, fact_set_id: facts.object_id });
      return { job, result, facts, view, execution };
    }
    try {
      await connect(page);
      const output = name === 'output_number' ? 'number' : name === 'output_dashboard' ? 'dashboard' : 'both';
      const first = await query(input.oracle, output);
      await page.screenshot({ path: path.join(folder, 'oracle-primary.png'), fullPage: true });
      if (name === 'number') {
        await expect(page.getByTestId('renderer-number')).toContainText('38.00');
        await query(input.extras.zero); await expect(page.getByTestId('renderer-number')).toContainText('0.00');
        await query(input.extras.null); await expect(page.getByTestId('renderer-number')).toContainText('—');
        await expect(page.getByTestId('renderer-number')).not.toContainText('0.00');
        await expect(page.getByTestId('completeness')).toContainText('Incomplete');
      }
      if (name === 'table') {
        const cells = await page.getByTestId('renderer-table').locator('tbody tr').allTextContents();
        expect(cells).toHaveLength(input.oracle.expected_rows.length);
        for (const row of input.oracle.expected_rows) for (const value of row) await expect(page.getByTestId('renderer-table')).toContainText(String(value));
      }
      if (name === 'bar' || name === 'line') {
        const renderer = page.getByTestId('renderer-' + name);
        const svg = renderer.locator('[role="img"] svg');
        await expect(svg).toBeVisible();
        const series = name === 'bar' ? svg.locator('path[fill="#242522"]') : svg.locator('path[stroke="#242522"]');
        await expect(series.first()).toBeVisible();
        await renderer.locator('summary').click();
        const table = renderer.getByTestId('renderer-table');
        await expect(table.locator('tbody tr')).toHaveCount(input.oracle.expected_rows.length);
        for (const [i, row] of input.oracle.expected_rows.entries()) {
          const cells = table.locator('tbody tr').nth(i).locator('td');
          await expect(cells.nth(0)).toHaveText(String(row[0]));
          await expect(cells.nth(1)).toHaveText(String(row[1]));
        }
        if (name === 'line') {
          await query(input.extras.gap);
          await expect(renderer.locator('.chart-gap')).toHaveText('Missing');
          const line = svg.locator('path[stroke="#242522"]').first();
          expect((await line.getAttribute('d'))?.match(/M/g)).toHaveLength(2);
        } else {
          await query(input.extras.zero_bar);
          await renderer.locator('summary').click();
          await expect(renderer.getByTestId('renderer-table').locator('tbody tr').first().locator('td').last()).toHaveText('0.00');
        }
      }
      if (name === 'output_number') { expect(first.job.outputs.document_id).toBeNull(); await expect(page.locator('.facts')).toContainText('38.00'); }
      if (name === 'output_both') {
        await expect(page.locator('.facts')).toContainText('38.00'); expect(first.view!.results[0].object_id).toBe(first.facts.result_id);
        const preset = input.extras.preset;
        await page.getByRole('tab', { name: 'Offline scenario', exact: true }).click();
        await page.getByLabel('Scenario ID', { exact: true }).fill('q04');
        const submittedAt = performance.now(), submittedAtUtc = new Date().toISOString(), observation = terminalObservation(submittedAt, positiveQueryBudgetMs);
        const submitted = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/requests'), { timeout: observation.remaining() });
        await page.getByRole('button', { name: 'Run query', exact: true }).click({ timeout: observation.remaining() });
        const accepted = await submitted; expect(accepted.status()).toBe(202);
        let job: JobSnapshot = await accepted.json();
        const attempt: typeof attempts[number] = { request_id: job.request_id, job_id: job.object_id, state: job.state, observed_at: new Date().toISOString(), submitted_at: submittedAtUtc };
        attempts.push(attempt);
        job = await observeTerminal({ remaining: observation.remaining,
          read: remaining => get<JobSnapshot>('/jobs/' + job.object_id, remaining),
          observed: async value => { attempt.state = value.state; attempt.observed_at = new Date().toISOString(); if (value.error) attempt.error_code = value.error.code; await progress('preset-job-observed'); }
        });
        attempt.terminal_elapsed_ms = performance.now() - submittedAt;
        requireAnsweredTerminal(job); expect(job.mode).toBe('offline_scenario'); expect(job.output_mode).toBe('both');
        const result = await get<ResultEnvelope>('/results/' + job.outputs.result_ids[0]);
        expect(result.rows).toEqual(preset.expected_rows); expect(result.columns).toEqual(preset.expected_columns);
        ids.push({ request_id: job.request_id, job_id: job.object_id, version_id: job.outputs.version_id, binding_id: job.outputs.run_binding_id,
          query_id: result.query_id, result_id: result.object_id, execution_id: result.execution_id, fact_set_id: job.outputs.fact_set_id });
        await expect(page.getByTestId('renderer-number')).toContainText('72.00');
        await expect(page.getByTestId('renderer-number')).toContainText('kWh');
        await expect(page.getByText('Preset question demo', { exact: true })).toBeVisible();
        await page.getByRole('tab', { name: 'Natural language', exact: true }).click();
        await expect(page.getByText('Preset question demo', { exact: true })).toBeVisible();
        await page.getByRole('button', { name: '中文', exact: true }).click();
        await expect(page.getByText('预设问题演示', { exact: true })).toBeVisible();
        await expect(page.getByTestId('renderer-number')).toContainText('72.00');
        await page.screenshot({ path: path.join(folder, 'preset-demo-zh.png'), fullPage: true });
        await page.getByRole('button', { name: 'EN', exact: true }).click();
        await expect(page.getByText('Preset question demo', { exact: true })).toBeVisible();
        await page.screenshot({ path: path.join(folder, 'preset-demo-en.png'), fullPage: true });
        await page.getByLabel('Provider ID', { exact: true }).fill('missing_provider');
        await page.getByLabel('Question', { exact: true }).fill('Show the latest value');
        const liveSubmitted = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/requests'));
        await page.getByRole('button', { name: 'Run query', exact: true }).click();
        let live: JobSnapshot = await (await liveSubmitted).json(); expect(live.mode).toBe('live');
        await expect.poll(async () => { live = await get<JobSnapshot>('/jobs/' + live.object_id); return ['failed', 'completed'].includes(live.state); }).toBeTruthy();
        expect(live.error?.code).toBe('model_unavailable'); expect(live.budget.usage_status).toBe('not_called');
        await expect(page.getByTestId('preset-demo-label')).toHaveCount(0);
        await expect(page.getByTestId('renderer-number')).toHaveCount(0);
        responses.push({ assertion: 'preset label persists through tab/locale changes; live has no demo label', preset_job_id: job.object_id, live_job_id: live.object_id });
      }
      if (name === 'edit_style_table') {
        const before = first.view!, endpoint = '/dashboards/' + before.version.dashboard_id;
        await page.getByText('Style', { exact: true }).first().click();
        await page.getByLabel('Title', { exact: true }).last().fill('Verified presentation edit');
        await page.getByRole('button', { name: 'Save new version', exact: true }).click();
        await expect(page.getByTestId('dashboard')).toContainText('Verified presentation edit');
        const styled = await get<DashboardReadView>(endpoint);
        expect(styled.version.parent_version_id).toBe(before.version.object_id); expect(styled.version.object_id).not.toBe(before.version.object_id);
        expect(styled.results).toEqual(before.results);
        expect(styled.version.document_snapshot.widgets[0].grid).toEqual(before.version.document_snapshot.widgets[0].grid);
        await page.getByText('Style', { exact: true }).first().click();
        await page.getByRole('button', { name: 'Switch to table', exact: true }).click();
        await expect(page.getByTestId('renderer-table')).toBeVisible();
        const after = await get<DashboardReadView>(endpoint);
        expect(after.version.parent_version_id).toBe(styled.version.object_id); expect(after.version.object_id).not.toBe(styled.version.object_id); expect(after.results).toEqual(before.results);
        expect(after.version.document_snapshot.widgets[0].query_id).toBe(before.version.document_snapshot.widgets[0].query_id);
        expect((await nativeAction('count', input.workspace_id)).count).toBe(first.execution.count);
        ids.push({ edited_version_ids: [styled.version.object_id, after.version.object_id], binding_id: after.binding?.binding_id });
      }
      if (name === 'source_drawer') {
        await page.getByRole('button', { name: 'Sources', exact: true }).click();
        for (const evidence of first.view!.evidence) {
          await expect(page.getByTestId('source-evidence')).toContainText(evidence.query_id);
          await expect(page.getByRole('dialog')).toContainText(evidence.pins.catalog_release_id);
        }
        await expect(page.getByRole('dialog')).toContainText('redacted');
        await expect(page.getByRole('dialog').locator('input,textarea,select')).toHaveCount(0);
        expect((await nativeAction('count', input.workspace_id)).count).toBe(first.execution.count);
      }
      if (name === 'refresh_view_restart') {
        const before = first.view!, endpoint = '/dashboards/' + before.version.dashboard_id;
        const refreshStartedAt = performance.now();
        const refreshObservation = terminalObservation(refreshStartedAt, positiveQueryBudgetMs);
        await page.getByRole('button', { name: 'Run same snapshot', exact: true }).click({ timeout: refreshObservation.remaining() });
        let refreshed: DashboardReadView = before;
        await expect.poll(async () => { refreshed = await get<DashboardReadView>(endpoint, refreshObservation.remaining()); return refreshed.binding_revision; }, { timeout: refreshObservation.remaining() }).toBeGreaterThan(before.binding_revision);
        await expect(page.getByTestId('renderer-number')).toContainText('38.00');
        expect(refreshed.version).toEqual(before.version); expect(refreshed.results[0].object_id).not.toBe(before.results[0].object_id);
        expect(refreshed.results[0].data_revision).toBe(before.results[0].data_revision); expect(refreshed.results[0].pins).toEqual(before.results[0].pins);
        expect((await nativeAction('count', input.workspace_id)).count).toBe(first.execution.count + 1);
        // Let the page close its live reads before the intentional outage.
        // The browser context retains the same session for the reopened view.
        await page.goto('about:blank');
        await nativeAction('restart', input.workspace_id);
        const after = await get<DashboardReadView>(endpoint); expect(after).toEqual(refreshed);
        await connect(page); await page.getByText('Open saved dashboard', { exact: true }).first().click();
        await page.getByLabel('Dashboard ID', { exact: true }).fill(before.version.dashboard_id);
        await page.getByRole('button', { name: 'Open saved dashboard', exact: true }).click();
        await expect(page.getByTestId('renderer-number')).toContainText('38.00');
        ids.push({ refreshed_result_id: refreshed.results[0].object_id, binding_id: refreshed.binding?.binding_id, binding_revision: refreshed.binding_revision, real_restart: true });
      }
      if (name === 'renamed_nonenergy') {
        expect(input.workspace_id).not.toBe('w_demo');
        await expect(page.getByLabel('Metric', { exact: true })).toContainText('配送件数');
        await expect(page.getByTestId('renderer-number')).toContainText('17');
        expect(first.result.columns[0].unit).toBe('件');
      }
      if (name === 'mobile_bilingual') {
        await page.setViewportSize({ width: 375, height: 812 }); await page.getByRole('button', { name: '中文', exact: true }).click();
        await expect(page.getByRole('button', { name: '来源', exact: true })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
        await page.screenshot({ path: path.join(folder, 'mobile-zh.png'), fullPage: true });
        await page.getByRole('button', { name: 'EN', exact: true }).click(); await expect(page.getByRole('button', { name: 'Sources', exact: true })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
        await page.screenshot({ path: path.join(folder, 'mobile-en.png'), fullPage: true });
        await page.setViewportSize({ width: 1440, height: 900 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
        // A real rejected query must clear the preceding chart, then a valid retry recovers.
        await page.getByLabel('Metric', { exact: true }).selectOption('m_meter_end');
        await page.getByLabel('Operator', { exact: true }).selectOption('sum');
        const refused = page.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/requests'));
        await page.getByRole('button', { name: 'Run query', exact: true }).click();
        let rejected: JobSnapshot = await (await refused).json();
        await expect.poll(async () => { rejected = await get<JobSnapshot>('/jobs/' + rejected.object_id); return ['failed','completed'].includes(rejected.state); }).toBeTruthy();
        expect(rejected.error?.code).toBe('illegal_aggregation');
        await expect(page.getByTestId('renderer-number')).toHaveCount(0);
        await expect(page.getByRole('alert')).toContainText('Aggregation is not permitted');
        await query(input.oracle);
        await nativeAction('revoke', input.workspace_id); permissionChanged = true;
        await page.evaluate(() => window.dispatchEvent(new Event('focus')));
        await expect(page.getByTestId('renderer-number')).toHaveCount(0);
        await expect(page.locator('.result-stage')).toContainText('Permissions changed. Run a new authorized query.');
        const revoked = await get<DashboardReadView>('/dashboards/' + first.view!.version.dashboard_id);
        expect(revoked.binding).toBeNull(); expect(revoked.results).toEqual([]); expect(revoked.facts).toEqual([]); expect(revoked.evidence).toEqual([]);
        expect(revoked.refresh.state).toBe('stale'); expect(revoked.refresh.error?.code).toBe('stale_authorization');
      }
      expect(errors).toEqual([]); status = 'PASS';
    } catch (error) { failure = String(error); await progress('failed'); throw error; }
    finally {
      try {
        executionEvidence = await nativeAction('capture', input.workspace_id, caseId, status === 'PASS' ? 'case-completed' : 'case-failed');
      } catch (error) { executionEvidence = { capture_error: String(error) }; }
      await Promise.allSettled([...pending]);
      await page.screenshot({ path: path.join(folder, 'screen.png'), fullPage: true }).catch(() => undefined);
      await context.tracing.stop({ path: path.join(folder, 'trace.zip') }).catch(() => undefined);
      await writeFile(path.join(folder, 'report.json'), JSON.stringify({ case_id: caseId, status, failure, errors, ids, attempts, responses,
        query_budget_ms: positiveQueryBudgetMs, terminal_wait_ms: terminalWaitMs, terminal_allowance_ms: terminalAllowanceMs,
        terminal_clock_origin: 'submission', execution_evidence: executionEvidence,
        case_timeout_ms: caseTimeoutMs,
        scope: process.env.CONTRACTBI_WORKBENCH_SCOPE, permission_changed: permissionChanged, explained_console: null, native_backend: true, route_interceptions: 0 }, null, 2));
      await info.attach('authorized-ids', { contentType: 'application/json', body: JSON.stringify({ case_id: caseId, ids }) });
    }
  });
});
