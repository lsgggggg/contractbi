import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: '../tests/e2e',
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 30_000 },
  outputDir: process.env.CONTRACTBI_BROWSER_OUTPUT,
  use: {
    baseURL: process.env.CONTRACTBI_BROWSER_URL,
    browserName: 'chromium',
    headless: true,
    serviceWorkers: 'block',
    trace: 'off',
    screenshot: 'off',
    launchOptions: {
      timeout: 60_000,
      args: ['--disable-background-networking', '--disable-component-update',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
    },
  },
  projects: [
    { name: 'storage', testMatch: 'storage/state.spec.cjs' },
    { name: 'requests', testMatch: 'application/requests.spec.ts' },
    { name: 'workbench', testMatch: 'workbench/workbench.spec.ts' },
    { name: 'demo', testMatch: 'demo/showcase.spec.ts' },
  ],
});
