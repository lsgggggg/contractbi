import { test, expect } from 'vitest';
import { chromium, type Browser, type BrowserServer, type Page } from '@playwright/test';
import { ApiClient } from '../client';
import { type NativeOwnership, runNativePhases } from './native-phases';

test('workbench.UNIT.web_native_fetch_receiver', async () => {
  // Execute the compiled production class against Chromium's native Window.fetch.
  // A data URL keeps this receiver regression independent of backend/network fixtures.
  let browser: Browser | undefined;
  let server: BrowserServer | undefined;
  let page: Page | undefined;
  await runNativePhases({
    startup: async (budget, registerCleanup, substep) => {
      const started = performance.now();
      // launchServer provides the public kill handle needed if graceful close hangs.
      const launching = chromium.launchServer({ headless: true, timeout: 120_000, host: '127.0.0.1' });
      const ownership: NativeOwnership = { label: 'cold native Chromium', launch_state: 'pending',
        pid: null, process_exited: null, kill_state: 'idle' };
      const control = registerCleanup(async () => {
        const owned = await launching.catch(() => undefined);
        if (!owned) return;
        ownership.kill_state = 'running'; control.recordOwnership();
        try { await owned.kill(); ownership.kill_state = 'completed'; }
        catch (cause) {
          ownership.kill_state = 'failed'; ownership.error = String(cause); throw cause;
        } finally { control.recordOwnership(); }
      }, () => ({ ...ownership, process_exited: server ?
        server.process().exitCode !== null || server.process().signalCode !== null : null }));
      void launching.then(owned => {
        server = owned; ownership.launch_state = 'started'; ownership.pid = owned.process().pid ?? null;
        control.recordOwnership();
      }, cause => {
        ownership.launch_state = 'failed'; ownership.error = String(cause); control.recordOwnership();
      });
      server = await launching;
      if (control.isCancelled()) return;
      const remaining = budget - (performance.now() - started);
      if (remaining <= 0) throw new Error('startup deadline exceeded before connect');
      browser = await chromium.connect(server.wsEndpoint(), { timeout: remaining });
      if (control.isCancelled()) return;
      page = await substep('newPage', () => browser!.newPage());
    },
    action: async (substep) => {
      if (!page) throw new Error('native page did not start');
      const observed = await substep('evaluate', () => page!.evaluate(async source => {
        const path = 'data:application/json,%7B%22native%22%3Atrue%7D';
        const wrongReceiver = { transport: globalThis.fetch };
        let rejected = false;
        try { await wrongReceiver.transport(path); }
        catch (error) { rejected = error instanceof TypeError && error.message.includes('Illegal invocation'); }
        const Client = (0, eval)('(' + source + ')');
        const value = await new Client('workspace1', '').read(path);
        return { rejected, value };
      }, ApiClient.toString()));
      expect(observed).toEqual({ rejected: true, value: { native: true } });
    },
    teardown: async () => {
      await browser?.close();
      // A connected Browser.close disconnects; also close the owned server process.
      await server?.close();
    },
  });
}, 185_000);
