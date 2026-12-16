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
  const scenario = { [stations]: 'showcase_stations', [trend]: 'showcase_trend', [total]: 'showcase_total', [closing]: 'showcase_closing' }[name];
  const submit = page.waitForResponse(response => response.url().endsWith('/requests') && response.request().method() === 'POST' &&
    response.request().postDataJSON()?.payload?.scenario_id === scenario);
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
  await expect(page.getByTestId('single-view').getByTestId('dashboard')).toBeVisible();
  await expect(page.getByTestId('job-state')).toHaveAttribute('data-job-id', accepted.object_id);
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

  await readyBoard(page);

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
    await expect(page.getByTestId('overview-board')).toHaveCount(0);
    await expect(page.getByTestId('board-focus-dialog')).toHaveCount(0);
  } finally {
    resumeSwitch();
  }
  const analystSession = await (await switched).json();
  await expect(analyst).toHaveAttribute('aria-pressed', 'true');
  await expect(metric.locator('option')).toHaveCount(1);
  await expect(metric).toHaveValue('m_used');
  await readyBoard(page, true);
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
  await readyBoard(page);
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


async function readyBoard(page: Page, restricted = false) {
  const board = page.getByTestId('overview-board');
  await expect(board).toBeVisible();
  await expect(board.locator('[data-testid^="board-card-"]')).toHaveCount(7);
  await expect(board.locator('[data-status="loading"]')).toHaveCount(0, { timeout: 120_000 });
  await expect(board.locator('[data-status="error"]')).toHaveCount(0);
  await expect(board.getByTestId('board-locked-card')).toHaveCount(restricted ? 3 : 0);
}

async function menu(page: Page, cardId: string) {
  const card = page.getByTestId('board-card-' + cardId);
  await card.getByTestId('card-menu').locator('summary').click();
  return card;
}

async function downloadedBytes(download: import('@playwright/test').Download) {
  const stream = await download.createReadStream(), chunks: Buffer[] = [];
  for await (const chunk of stream!) chunks.push(Buffer.from(chunk));
  return Buffer.concat(chunks);
}

test('overview supports native focus, exact exports, layout, orchestration and authenticated restore', async ({ page }, info) => {
  test.setTimeout(300_000);
  await page.setViewportSize({ width: 1920, height: 1080 });
  const scenarios: string[] = [];
  page.on('request', request => {
    if (request.method() === 'POST' && request.url().endsWith('/requests')) scenarios.push(request.postDataJSON().payload.scenario_id);
  });
  await page.goto('/'); await page.getByRole('button', { name: 'EN', exact: true }).click(); await readyBoard(page);
  expect(scenarios).toHaveLength(6); expect(scenarios.filter(s => s === 'showcase_closing')).toHaveLength(1);
  const board = page.getByTestId('overview-board');
  await expect(page.getByRole('tab', { name: 'Natural language', exact: true })).toHaveCount(0);
  await expect(board.getByTestId('board-card-reported_total')).toContainText('107,707.42');
  await expect(board.getByTestId('board-card-station_day_records')).toContainText('180');
  await expect(board.getByTestId('board-card-closing_coverage')).toContainText('5 / 6');
  const matrix = board.getByTestId('board-card-station_day_matrix');
  await expect(matrix.getByTestId('renderer-heatmap').locator('svg')).toBeVisible();
  // Exact NULL and authorized row count remain inspectable even if ECharts groups missing symbols.
  const matrixMenu = await menu(page, 'station_day_matrix');
  await matrixMenu.getByRole('combobox', { name: 'Chart type', exact: true }).selectOption('table');
  const matrixRows = matrix.getByTestId('renderer-table').locator('tbody tr');
  await expect(matrixRows).toHaveCount(180);
  await expect(matrixRows.filter({ hasText: 'East-D' }).filter({ hasText: '2026-09-15' })).toContainText('Missing');
  await (await menu(page, 'station_day_matrix')).getByRole('combobox', { name: 'Chart type', exact: true }).selectOption('heatmap');

  await (await menu(page, 'station_usage')).getByTestId('card-sources').click();
  const sourceDrawer = page.getByTestId('board-source-dialog');
  await expect(sourceDrawer).toContainText('Sources and metric contract');
  await expect(sourceDrawer).toContainText('DuckDB');
  await page.keyboard.press('Escape'); await expect(sourceDrawer).toHaveCount(0);
  await page.getByTestId('board-sidebar').click(); await expect(page.getByTestId('query-sidebar')).toBeHidden();
  await page.getByTestId('board-wide').click(); await expect(page.locator('.app-shell')).toHaveClass(/wide-canvas/);
  expect(await page.locator('.app-shell').evaluate(e => getComputedStyle(e).maxWidth)).toBe('none');
  await page.getByTestId('board-density').selectOption('compact');
  const small = await matrix.locator('.chart').evaluate(e => e.clientHeight);
  await page.getByTestId('board-density').selectOption('inspect');
  expect(await matrix.locator('.chart').evaluate(e => e.clientHeight)).toBeGreaterThan(small);
  expect(await board.evaluate(e => getComputedStyle(e).transform)).toBe('none');
  await page.getByTestId('board-density').selectOption('standard');
  const card = board.getByTestId('board-card-station_usage'), trigger = card.getByTestId('card-focus');
  const cardHeight = await card.locator('.chart').evaluate(e => e.clientHeight), beforeFocusQueries = scenarios.length;
  await trigger.click(); const focus = page.getByTestId('board-focus-dialog');
  await expect(focus).toBeVisible(); await expect(focus.getByTestId('renderer-bar').locator('svg')).toBeVisible();
  expect(Number(await focus.locator('.chart svg').getAttribute('height'))).toBeGreaterThan(cardHeight * 1.5);
  await expect(focus.getByTestId('focus-close')).toBeFocused();
  await page.keyboard.press('Tab'); await expect(focus.getByTestId('focus-close')).not.toBeFocused();
  await focus.getByTestId('focus-variant-hbar').click(); await expect(focus.getByTestId('renderer-hbar')).toBeVisible();
  await focus.getByTestId('focus-variant-donut').click(); await expect(focus.getByTestId('renderer-donut')).toBeVisible();
  await focus.getByTestId('focus-sources').locator('summary').click();
  await expect(focus.getByTestId('board-source-panel')).toContainText('DuckDB');
  await expect(page.getByRole('dialog')).toHaveCount(1);
  await focus.getByTestId('focus-exact').locator('summary').click();
  await expect(focus.getByTestId('focus-exact').getByTestId('renderer-table').locator('tbody tr')).toHaveCount(6);
  const svgPromise = page.waitForEvent('download'); await focus.getByTestId('focus-export-svg').click();
  const svg = await downloadedBytes(await svgPromise); expect(svg.toString()).toContain('<svg');
  const pngPromise = page.waitForEvent('download'); await focus.getByTestId('focus-export-png').click();
  const png = await downloadedBytes(await pngPromise);
  expect([...png.subarray(0, 8)]).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
  expect(png.toString('ascii', 12, 16)).toBe('IHDR'); expect(png.readUInt32BE(20)).toBeGreaterThan(cardHeight * 1.5);
  await page.screenshot({ path: info.outputPath('board-focus.png') });
  await page.keyboard.press('Escape'); await expect(focus).toHaveCount(0); await expect(trigger).toBeFocused();
  expect(scenarios).toHaveLength(beforeFocusQueries);

  await board.getByTestId('board-card-closing_registers').getByTestId('card-focus').click();
  await expect(focus.getByTestId('focus-variant-donut')).toHaveCount(0);
  await focus.getByTestId('focus-variant-table').click(); await expect(focus.getByTestId('renderer-table').first()).toBeVisible();
  await focus.getByTestId('focus-close').click();
  await page.getByTestId('board-sidebar').click();
  await displayedQuery(page, stations); await page.getByTestId('add-to-board').click();
  await expect(board.locator('[data-testid^="board-card-"]')).toHaveCount(8);
  const added = board.locator('[data-testid^="board-card-card_"]').last();
  await added.getByTestId('card-menu').locator('summary').click(); await added.getByTestId('card-width').click();
  await expect(added).toHaveAttribute('data-span', '12');
  const addedId = await added.getAttribute('data-testid');
  const reads: string[] = []; page.on('request', r => { if (r.method() === 'GET' && /\/dashboards\/[^/]+$/.test(new URL(r.url()).pathname)) reads.push(r.url()); });
  const beforeReloadQueries = scenarios.length;
  await page.reload(); await page.getByRole('button', { name: 'EN', exact: true }).click();
  await expect(board.locator('[data-status="ready"]')).toHaveCount(8, { timeout: 120_000 });
  await expect(page.getByTestId(addedId!)).toHaveAttribute('data-span', '12');
  expect(reads).toHaveLength(8); expect(scenarios).toHaveLength(beforeReloadQueries);
  const raw = await page.evaluate(() => Object.keys(localStorage).filter(k => k.includes('board_schema_v1')).map(k => localStorage.getItem(k)).join(''));
  expect(raw).not.toMatch(/107707|27588|csrf|result_envelope|facts|evidence|rows/i);
  const restored = page.getByTestId(addedId!); await restored.getByTestId('card-menu').locator('summary').click(); await restored.getByTestId('card-remove').click();
  await expect(board.locator('[data-testid^="board-card-"]')).toHaveCount(7);
  await page.getByTestId('board-restore').click(); await readyBoard(page);
  await page.screenshot({ path: info.outputPath('overview-board.png'), fullPage: true });

  await board.getByTestId('board-card-reported_total').getByTestId('card-focus').click();
  const switched = page.waitForResponse(r => r.url().endsWith('/api/v1/demo/session'));
  // Keyboard activation reaches the role control while a native modal makes the background inert.
  await page.evaluate(() => { const role = [...document.querySelectorAll<HTMLButtonElement>('.demo-roles button')].find(b => b.textContent?.includes('demo_analyst')); role?.click(); });
  await switched; await readyBoard(page, true);
  await expect(page.getByTestId('board-focus-dialog')).toHaveCount(0);
  await expect(board).not.toContainText('107,707.42'); await expect(board.getByTestId('board-card-reported_total')).toContainText('27,588.20');
  for (const id of ['station_day_records', 'closing_coverage', 'closing_registers']) {
    await expect(board.getByTestId('board-card-' + id)).toHaveAttribute('data-status', 'denied');
    await expect(board.getByTestId('board-card-' + id)).toContainText('No query was submitted');
  }
  await expect(board.getByTestId('board-card-station_day_matrix')).not.toContainText('East-D');
});

test('saved references are reauthenticated and a revoked or missing card cannot recover cached values', async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto('/'); await page.getByRole('button', { name: 'EN', exact: true }).click(); await readyBoard(page);
  let rejected = false;
  await page.route('**/api/v1/workspaces/w_showcase/dashboards/*', async route => {
    if (!rejected && route.request().method() === 'GET') {
      rejected = true; await route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ error: { code: 'access_denied', message_key: 'access_denied', retryable: false, safe_context: {} } }) });
    } else await route.continue();
  });
  await page.reload(); await page.getByRole('button', { name: 'EN', exact: true }).click();
  const board = page.getByTestId('overview-board');
  await expect(board.locator('[data-status="loading"]')).toHaveCount(0, { timeout: 120_000 });
  await expect(board.locator('[data-status="ready"]')).toHaveCount(6); await expect(board.getByTestId('board-locked-card')).toHaveCount(1);
  await expect(board.getByTestId('board-locked-card')).toContainText('HTTP 404');
});
