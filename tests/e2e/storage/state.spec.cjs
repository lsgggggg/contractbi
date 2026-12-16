const { test, expect } = require('@playwright/test');
const { readFile, writeFile, stat } = require('node:fs/promises');
const { join } = require('node:path');

test('storage.browser', async ({ page, context, baseURL }) => {
  const input = JSON.parse(await readFile(process.env.CONTRACTBI_STORAGE_INPUT, 'utf8'));
  const stage = input.stage;
  const observations = { case_id: 'storage.browser', stage, real_browser_executed: false,
    responses: [], failed_requests: [], page_errors: [], console_errors: [], external_requests: 0 };
  const base = '/api/v1/workspaces/w_demo';
  const activate = async locator => {
    await expect(locator).toBeVisible();
    await expect(locator).toBeEnabled();
    // Native keyboard activation does not wait for pointer animation stability.
    await locator.press('Enter');
  };
  const get = async path => {
    const response = await page.request.get(base + path);
    expect(response.status()).toBe(200);
    return response.json();
  };
  page.on('pageerror', error => observations.page_errors.push(error.name));
  page.on('console', message => {
    if (message.type() !== 'error') return;
    if (message.location().url === new URL('/api/v1/demo/bootstrap', baseURL).href &&
        message.text() === 'Failed to load resource: the server responded with a status of 404 (Not Found)') return;
    observations.console_errors.push('console_error');
  });
  page.on('requestfailed', request => observations.failed_requests.push({
    pathname: new URL(request.url()).pathname, error: request.failure()?.errorText }));
  page.on('response', response => {
    const pathname = new URL(response.url()).pathname;
    if (pathname === '/' || pathname.startsWith('/assets/') || pathname.startsWith('/api/v1/') || pathname.startsWith('/health/'))
      observations.responses.push({ pathname, status: response.status() });
  });
  const origin = new URL(process.env.CONTRACTBI_BROWSER_URL).origin;
  // Route only forbidden origins; permitted local assets use native transport.
  const escapedOrigin = origin.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  await context.route(new RegExp('^(?!' + escapedOrigin + '(?:/|$))'), route => {
    observations.external_requests += 1;
    return route.abort('blockedbyclient');
  });
  try {
    expect(context.browser().browserType().name()).toBe('chromium');
    observations.real_browser_executed = true;
    observations.chromium_version = context.browser().version();
    const info = await stat(input.session_bridge);
    expect(info.mode & 0o077).toBe(0); expect(info.uid).toBe(process.getuid());
    const bridge = JSON.parse(await readFile(input.session_bridge, 'utf8'));
    await context.addCookies(bridge.cookies);
    await context.setExtraHTTPHeaders(bridge.headers);
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('button', { name: 'EN', exact: true })).toBeVisible();
    await activate(page.getByRole('button', { name: 'EN', exact: true }));
    await page.getByLabel('Workspace ID', { exact: true }).fill('w_demo');
    await page.getByLabel('Catalog release ID', { exact: true }).fill(input.catalog_release_id);
    await activate(page.getByRole('button', { name: 'Connect', exact: true }));
    await expect(page.getByText('Ready', { exact: true })).toBeVisible();
    await expect(page.getByLabel('One-time bootstrap token', { exact: true })).toHaveValue('');
    observations.real_session_ready = true;
    if (stage === 'save') {
      await page.getByRole('combobox', { name: 'Output', exact: true }).selectOption('both');
      await page.getByRole('combobox', { name: 'Metric', exact: true }).selectOption('m_used');
      await page.getByRole('combobox', { name: 'Operator', exact: true }).selectOption('sum');
      await page.getByRole('combobox', { name: 'Display', exact: true }).selectOption('number');
      await page.getByLabel('Timezone', { exact: true }).fill('Asia/Shanghai');
      await page.getByRole('combobox', { name: 'Time dimension', exact: true }).selectOption('d_day');
      await page.getByLabel('Start', { exact: true }).fill('2026-09-27');
      await page.getByLabel('End', { exact: true }).fill('2026-09-30');
      await activate(page.locator('summary').filter({ hasText: /^Exact dimension filter$/ }).first());
      await page.getByRole('combobox', { name: 'Filter dimension', exact: true }).selectOption('d_site');
      await page.getByLabel('String value', { exact: true }).fill('A');
      const pending = page.waitForResponse(r => r.url().endsWith(base + '/requests') && r.request().method() === 'POST');
      await activate(page.getByRole('button', { name: 'Run query', exact: true }));
      const response = await pending; expect(response.status()).toBe(202);
      let job = await response.json();
      await expect.poll(async () => {
        job = await get('/jobs/' + job.object_id);
        return ['completed', 'failed', 'cancelled', 'interrupted'].includes(job.state);
      }).toBeTruthy();
      expect(job.state).toBe('completed'); expect(job.outcome).toBe('answered');
      expect(job.outputs.document_id).toBeTruthy(); expect(job.outputs.run_binding_id).toBeTruthy();
      const endpoint = '/dashboards/' + job.outputs.document_id;
      const original = await get(endpoint);
      expect(original.results[0].rows).toEqual(input.expected_rows);
      await expect(page.getByTestId('dashboard')).toBeVisible();
      await expect(page.getByTestId('renderer-number').first()).toContainText(String(input.expected_rows[0][0]));
      await activate(page.locator('summary').filter({ hasText: /^Style$/ }).first());
      await page.getByLabel('Title', { exact: true }).last().fill('Persistent state proof');
      const saving = page.waitForResponse(r => r.url().endsWith(endpoint + '/edits') && r.request().method() === 'POST');
      await activate(page.getByRole('button', { name: 'Save new version', exact: true }));
      const savedResponse = await saving; expect(savedResponse.status()).toBe(202);
      let editJob = await savedResponse.json();
      await expect.poll(async () => {
        editJob = await get('/jobs/' + editJob.object_id);
        return ['completed', 'failed', 'cancelled', 'interrupted'].includes(editJob.state);
      }).toBeTruthy();
      expect(editJob.state).toBe('completed');
      await expect(page.getByTestId('dashboard')).toContainText('Persistent state proof');
      const current = await get(endpoint);
      expect(current.version.parent_version_id).toBe(original.version.object_id);
      expect(current.version.object_id).not.toBe(original.version.object_id);
      expect(current.results).toEqual(original.results);
      const historical = await get(endpoint + '/versions/' + original.version.object_id);
      expect(historical.version).toEqual(original.version);
      expect(historical.results).toEqual(original.results);
      const versions = await get(endpoint + '/versions');
      expect(versions.items).toHaveLength(2);
      const saved = { job, editJob, original, current, historical, versions };
      await writeFile(input.saved_file, JSON.stringify(saved), { mode: 0o600 });
      Object.assign(observations, saved, { dashboard_id: job.outputs.document_id, actual_save: true });
    } else {
      expect(stage).toBe('restart');
      const saved = JSON.parse(await readFile(input.saved_file, 'utf8'));
      const id = saved.current.version.dashboard_id;
      await activate(page.locator('summary').filter({ hasText: /^Open saved dashboard$/ }).first());
      await page.getByLabel('Dashboard ID', { exact: true }).fill(id);
      await activate(page.getByRole('button', { name: 'Open saved dashboard', exact: true }));
      await expect(page.getByTestId('dashboard')).toContainText('Persistent state proof');
      await expect(page.getByTestId('renderer-number').first()).toContainText(String(input.expected_rows[0][0]));
      const current = await get('/dashboards/' + id);
      const historical = await get('/dashboards/' + id + '/versions/' + saved.original.version.object_id);
      const versions = await get('/dashboards/' + id + '/versions');
      expect(current).toEqual(saved.current); expect(historical).toEqual(saved.historical);
      expect(versions).toEqual(saved.versions);
      expect(await get('/jobs/' + saved.job.object_id)).toEqual(saved.job);
      expect(await get('/jobs/' + saved.editJob.object_id)).toEqual(saved.editJob);
      await activate(page.getByRole('button', { name: 'Versions', exact: true }));
      await activate(page.getByRole('button', { name: saved.original.version.object_id, exact: false }));
      await expect(page.getByText('Historical version · read only', { exact: true })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Save new version', exact: true })).toHaveCount(0);
      Object.assign(observations, { dashboard_id: id, current, historical, versions,
        saved_read_after_real_server_restart: true, same_session_after_restart: true });
    }
    await expect(page.getByRole('alert')).toHaveCount(0);
    expect(observations.page_errors).toEqual([]); expect(observations.console_errors).toEqual([]);
    expect(observations.external_requests).toBe(0);
    await page.screenshot({ path: join(input.report_dir, stage + '.png'), fullPage: true });
  } finally {
    await writeFile(join(input.report_dir, stage + '-observations.json'), JSON.stringify(observations, null, 2), { mode: 0o600 });
  }
});
