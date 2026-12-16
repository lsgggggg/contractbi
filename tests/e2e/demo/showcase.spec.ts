import { test, expect, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { editProposal } from '../../../web/src/features/dashboards/edits';
import type { DashboardReadView, JobSnapshot } from '../../../web/src/api/types';

const workspace = '/api/v1/workspaces/w_showcase';
const total = 'September total (reported usage)';
const stations = 'Energy use by station';
const trend = '30-day energy trend';
const closing = 'Closing meter by station';
const editTitle = 'Verified September energy trend';
const oracle = JSON.parse(readFileSync(resolve(__dirname, '../../oracles/energy-showcase.json'), 'utf8'));

function executions(dashboardId?: string) {
  const code = `
import json, sqlite3, sys
from pathlib import Path
db = Path(sys.argv[1])
with sqlite3.connect(db.as_uri() + '?mode=ro', uri=True) as connection:
    if len(sys.argv) == 3:
        print(connection.execute('SELECT MAX(ordinal) FROM document_versions WHERE dashboard_id=?',
                                (sys.argv[2],)).fetchone()[0])
        sys.exit(0)
    rows = connection.execute("SELECT storage_ref FROM artifacts WHERE workspace_id='w_showcase' AND kind='execution_record' AND available=1")
    records = [json.loads((db.parent / 'artifacts' / ref).read_bytes()) for (ref,) in rows]
payloads = [row.get('payload', row) for row in records]
print(len({row['execution_id'] for row in payloads if row['state'] == 'completed'}))
`;
  const value = execFileSync(process.env.CONTRACTBI_DEMO_PYTHON!, ['-c', code, process.env.CONTRACTBI_DEMO_DB!, ...(dashboardId ? [dashboardId] : [])], { encoding: 'utf8' });
  return Number(value.trim());
}

async function dashboard(page: Page, identifier: string): Promise<DashboardReadView> {
  const reply = await page.request.get(workspace + '/dashboards/' + identifier);
  expect(reply.status()).toBe(200);
  return reply.json();
}

async function displayedQuery(page: Page, name: string) {
  const submit = page.waitForResponse(response => response.url().endsWith('/requests') && response.request().method() === 'POST');
  await page.getByRole('button', { name, exact: false }).click();
  const response = await submit;
  expect(response.status()).toBe(202);
  const accepted: JobSnapshot = await response.json();
  let answered = accepted;
  await expect.poll(async () => {
    answered = await (await page.request.get(workspace + '/jobs/' + accepted.object_id)).json();
    return answered.outcome;
  }, { timeout: 60_000 }).toBe('answered');
  const view = await dashboard(page, answered.outputs.document_id!);
  await expect(page.getByTestId('dashboard')).toBeVisible();
  await expect(page.getByTestId('dashboard').getByText(view.version.object_id, { exact: true })).toBeVisible();
  await expect(page.getByTestId('preset-demo-label')).toBeVisible();
  return view;
}

async function openSaved(page: Page, identifier: string, status: number) {
  const panel = page.locator('.saved-dashboard');
  const open = await panel.evaluate(element => (element as HTMLDetailsElement).open);
  if (!open) await panel.locator('summary').click();
  await panel.getByRole('textbox', { name: 'Dashboard ID' }).fill(identifier);
  const pending = page.waitForResponse(response => response.url().endsWith('/dashboards/' + identifier));
  await panel.getByRole('button', { name: 'Open saved dashboard' }).click();
  expect((await pending).status()).toBe(status);
}

test('showcase opens, isolates both roles, and restores the saved history', async ({ page, baseURL }, testInfo) => {
  test.setTimeout(300_000);
  await page.setViewportSize({ width: 1440, height: 1240 });
  const pageErrors: string[] = [], outbound: string[] = [];
  page.on('request', request => {
    if (new URL(request.url()).origin !== new URL(baseURL!).origin) outbound.push(request.url());
  });
  page.on('pageerror', error => pageErrors.push(error.message));

  const signup = page.waitForResponse(response => response.url().endsWith('/api/v1/demo/session'));
  const bootstrap = page.waitForResponse(response => response.url().endsWith('/api/v1/demo/bootstrap') && response.ok());
  await page.goto('/');
  expect((await bootstrap).status()).toBe(200);
  expect((await (await signup).json()).actor_id).toBe('demo_editor');
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  const editor = page.getByRole('button', { name: /Full Demo/ });
  const analyst = page.getByRole('button', { name: /Restricted Analyst/ });
  const metric = page.getByRole('combobox', { name: 'Metric', exact: true });
  await expect(editor).toHaveAttribute('aria-pressed', 'true');
  await expect(metric.locator('option')).toHaveCount(3);
  await expect(page.getByRole('textbox', { name: 'Workspace ID' })).toHaveCount(0);

  // 2. Run the 6-station bar and 30-day line, then edit the same data three ways.
  await expect(page.getByTestId('run-mode')).toHaveText('Offline mode');
  await expect(metric.locator('option').allTextContents()).resolves.toEqual(expect.arrayContaining(['Energy Used', 'Closing Meter', 'Record Count']));
  const fullBar = await displayedQuery(page, stations);
  expect(fullBar.results[0].rows).toEqual(oracle.demo_editor.showcase_stations);
  const bar = page.getByTestId('renderer-bar');
  await expect(bar.locator('[role="img"] svg')).toBeVisible();
  const barPath = bar.locator('path[fill="#242522"]').first();
  await barPath.hover();
  await expect(bar.getByText(oracle.demo_editor.showcase_stations[0][0] + ' · ' +
    oracle.demo_editor.showcase_stations[0][1] + ' kWh', { exact: true })).toBeVisible();
  await page.getByRole('heading', { name: 'Reported energy use by station' }).first().hover();
  await page.screenshot({ path: testInfo.outputPath('full-editor.png'), fullPage: true });

  const full = await displayedQuery(page, trend);
  const identifier = full.version.dashboard_id;
  expect(full.results[0].rows).toEqual(oracle.demo_editor.showcase_trend);
  expect(full.results[0].completeness).toMatchObject({ status: 'incomplete', missing_cells: 1 });
  expect(full.evidence[0].sql_template).toBeNull();
  const line = page.getByTestId('renderer-line');
  const gap = line.locator('path[fill="#916d57"]');
  await expect(gap).toHaveCount(1);
  expect((await line.locator('path[stroke="#242522"]').first().getAttribute('d'))?.match(/M/g)).toHaveLength(2);
  await gap.hover();
  await expect(line.getByText('2026-09-15 · Missing', { exact: true })).toBeVisible();
  await line.locator('summary').click();
  await expect(line.getByTestId('renderer-table').locator('tbody tr').nth(14)).toContainText('Missing');
  await line.locator('summary').click();
  await page.getByRole('button', { name: '中文', exact: true }).click();
  await expect(page.getByTestId('dashboard')).toContainText('日用电量');
  await expect(page.getByTestId('dashboard')).toContainText('缺测单元格');
  await expect(page.getByRole('combobox', { name: '指标', exact: true }).locator('option').allTextContents()).resolves.toEqual(expect.arrayContaining(['用电量', '期末电表读数', '记录数']));
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  const chart = line.locator('[role="img"]');
  const wide = (await chart.boundingBox())!.width;
  await page.setViewportSize({ width: 1050, height: 1240 });
  await expect.poll(async () => Number(await chart.locator('svg').getAttribute('width'))).toBeLessThan(wide);
  await page.setViewportSize({ width: 1440, height: 1240 });
  await expect.poll(async () => Number(await chart.locator('svg').getAttribute('width'))).toBeCloseTo(wide, 0);
  await page.screenshot({ path: testInfo.outputPath('line-gap.png'), fullPage: true });

  const countBefore = executions();
  let edited = full, ordinal = executions(identifier);
  for (const display of ['bar', 'table', 'line']) {
    await page.locator('.widget-edit summary').click();
    const form = page.locator('.widget-edit');
    await form.getByRole('textbox', { name: 'Title' }).fill(editTitle);
    await form.getByRole('combobox', { name: 'Style' }).selectOption('blue');
    await form.getByRole('combobox', { name: 'Chart type' }).selectOption(display);
    await page.getByRole('button', { name: 'Save new version' }).click();
    await expect(page.getByTestId('renderer-' + display).first()).toBeVisible();
    await expect(page.getByTestId('dashboard').getByRole('heading', { name: editTitle })).toBeVisible();
    const next = await dashboard(page, identifier);
    expect(next.version.parent_version_id).toBe(edited.version.object_id);
    expect(executions(identifier)).toBe(++ordinal);
    expect(next.results).toEqual(full.results);
    expect(next.version.document_snapshot.widgets[0].style.color_token).toBe('blue');
    edited = next;
  }
  const countAfter = executions();
  expect(countAfter).toBe(countBefore);
  await page.getByRole('button', { name: 'Versions', exact: true }).click();
  await expect(page.getByRole('navigation', { name: 'Versions' })).toBeVisible();
  await page.getByRole('button', { name: 'Sources', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText('Missing cells');

  // 3. Clear the previous authorization's artifacts before the switch reaches the server.
  let resumeSwitch!: () => void;
  const pauseSwitch = new Promise<void>(resolve => { resumeSwitch = resolve; });
  await page.route('**/api/v1/demo/session', async route => {
    await pauseSwitch;
    await route.continue();
  }, { times: 1 });
  const switched = page.waitForResponse(response => response.url().endsWith('/api/v1/demo/session'));
  try {
    await analyst.press('Enter');
    await expect(page.getByText('Connecting to the demo…')).toBeVisible();
    await expect(page.getByTestId('dashboard')).toHaveCount(0);
    await expect(page.locator('.source-drawer, .facts, .standalone-result, .clarification, .error-banner')).toHaveCount(0);
    await expect(page.getByRole('navigation', { name: 'Versions' })).toHaveCount(0);
    await expect(metric).toHaveCount(0);
  } finally {
    resumeSwitch();
  }
  const analystSession = await (await switched).json();
  await expect(analyst).toHaveAttribute('aria-pressed', 'true');
  await expect(metric.locator('option')).toHaveCount(1);
  await expect(metric).toHaveValue('m_used');
  // 4. Repeat the exact same preset under the two-station authorization.
  await expect(page.getByText('Stations North-A and North-B only', { exact: true })).toBeVisible();
  const limited = await displayedQuery(page, stations);
  expect(limited.results[0].rows).toEqual(oracle.demo_analyst.showcase_stations);
  expect(limited.evidence[0].sql_template).toBeNull();
  await page.screenshot({ path: testInfo.outputPath('restricted-analyst.png'), fullPage: true });
  const limitedTotal = await displayedQuery(page, total);
  expect(limitedTotal.results[0].rows).toEqual(oracle.demo_analyst.showcase_total);
  await expect(page.getByTestId('renderer-number')).toContainText(oracle.demo_analyst.showcase_total[0][0]);
  await expect(page.getByRole('button', { name: new RegExp(closing) })).toBeDisabled();

  // 5. Attempt direct API access to denied edits, metrics and saved dashboards.

  const restrictedEdit = editProposal(limited, limited.version.document_snapshot.widgets[0],
    { kind: 'switch_table' }, 'edit_' + crypto.randomUUID());
  const deniedEdit = await page.request.post(workspace + '/dashboards/' + limited.version.dashboard_id + '/edits', {
    data: restrictedEdit, headers: { Origin: baseURL!, 'X-CSRF-Token': analystSession.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect([403, 404]).toContain(deniedEdit.status());
  expect((await deniedEdit.json()).error.code).toBe('access_denied');
  const forbiddenQuery = await page.request.post(workspace + '/requests', {
    headers: { Origin: baseURL!, 'X-CSRF-Token': analystSession.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
    data: { schema_version: 'openbi/request_submission/v1', object_id: 'request_' + crypto.randomUUID(),
      workspace_id: 'w_showcase', provenance: { origin: 'user', producer: 'contractbi', parents: [] },
      locale: 'en', output_mode: 'both', mode: 'offline_scenario', payload: { scenario_id: 'showcase_closing' } },
  });
  expect(forbiddenQuery.status()).toBe(202);
  const forbidden: JobSnapshot = await forbiddenQuery.json();
  let result: JobSnapshot;
  await expect.poll(async () => {
    result = await (await page.request.get(workspace + '/jobs/' + forbidden.object_id)).json();
    return result.outcome;
  }).toBe('denied');
  expect(result!.error?.code).toBe('access_denied');
  expect(result!.outputs.result_ids).toEqual([]);
  await openSaved(page, identifier, 404);
  await expect(page.getByRole('alert')).toHaveText(/Access denied/);
  await expect(page.getByTestId('dashboard')).toHaveCount(0);

  // 6. Restore roles after reload, inspect version history and the closing coverage.
  const restoredAnalyst = page.waitForResponse(response => response.url().endsWith('/api/v1/demo/session') && response.ok());
  await page.reload();
  expect((await (await restoredAnalyst).json()).actor_id).toBe('demo_analyst');
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  await expect(metric).toHaveValue('m_used');
  await editor.click();
  await expect(editor).toHaveAttribute('aria-pressed', 'true');
  const restoredEditor = page.waitForResponse(response => response.url().endsWith('/api/v1/demo/session') && response.ok());
  await page.reload();
  expect((await (await restoredEditor).json()).actor_id).toBe('demo_editor');
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  await expect(metric.locator('option')).toHaveCount(3);
  await openSaved(page, identifier, 200);
  await expect(page.getByTestId('dashboard').getByRole('heading', { name: editTitle })).toBeVisible();
  await page.getByRole('button', { name: 'Versions', exact: true }).click();
  const history = page.getByRole('navigation', { name: 'Versions' });
  await expect(history.getByRole('button', { name: new RegExp(full.version.object_id) })).toBeVisible();
  await expect(history.getByRole('button', { name: new RegExp(edited.version.object_id) })).toBeVisible();
  await history.getByRole('button', { name: new RegExp(full.version.object_id) }).click();
  await expect(page.getByText('Historical version', { exact: false })).toBeVisible();

  const fullTotal = await displayedQuery(page, total);
  expect(fullTotal.results[0].rows).toEqual(oracle.demo_editor.showcase_total);
  await expect(page.getByTestId('renderer-number')).toContainText(oracle.demo_editor.showcase_total[0][0]);
  const stock = await displayedQuery(page, closing);
  expect(stock.results[0].rows).toEqual(oracle.demo_editor.showcase_closing);
  expect(stock.results[0].completeness).toMatchObject({ status: 'incomplete', observed_entities: 5, expected_entities: 6, missing_cells: 1 });
  const sources = page.getByRole('button', { name: 'Sources', exact: true });
  await sources.click();
  const drawer = page.getByRole('dialog');
  await expect(drawer).toContainText('DuckDB');
  await expect(drawer).toContainText(stock.evidence[0].ast_hash);
  await expect(drawer).toContainText('5 / 6');
  await expect(drawer).toContainText('redacted: true');
  await expect(drawer).not.toContainText('meter_day');
  await page.screenshot({ path: testInfo.outputPath('source-drawer.png') });
  await page.keyboard.press('Escape');
  await expect(sources).toBeFocused();
  expect(pageErrors).toEqual([]);
  expect(outbound).toEqual([]);
  await writeFile(testInfo.outputPath('showcase-proof.json'), JSON.stringify({
    dashboard_id: identifier, original_version: full.version.object_id, edited_version: edited.version.object_id,
    execution_before_edit: countBefore, execution_after_edit: countAfter, reused_result: edited.results[0].object_id,
    full_station_rows: fullBar.results[0].rows, restricted_station_rows: limited.results[0].rows,
    full_total: fullTotal.results[0].rows, restricted_total: limitedTotal.results[0].rows,
    other_actor_dashboard_status: 404, edit_status: deniedEdit.status(), forbidden_metric: result!.error?.code,
    restored_roles: ['demo_analyst', 'demo_editor'], closing_readings: stock.results[0].rows,
    missing_cells: full.results[0].completeness.missing_cells, closing_coverage: stock.results[0].completeness,
  }, null, 2));
});
