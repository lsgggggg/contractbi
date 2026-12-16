import { afterEach, expect, test, vi } from 'vitest';
import { chooseActor, connectDemo, presetSubmission, readDemo, type DemoBootstrap } from '../../features/demo/showcase';
import { ApiClient } from '../client';
import { catalog } from './fixtures';

const demo: DemoBootstrap = {
  enabled: true, mode: 'offline', workspace_id: catalog.workspace_id, catalog_release_id: catalog.object_id,
  default_actor_id: 'demo_editor',
  personas: [{
    actor_id: 'demo_editor', name: { en: 'Full Demo', 'zh-CN': '全量演示者' },
    description: { en: 'All sites', 'zh-CN': '全部站点' }, actions: ['edit', 'read', 'query'], metric_ids: ['m_used'], sites: [],
  }, {
    actor_id: 'demo_analyst', name: { en: 'Restricted Analyst', 'zh-CN': '受限分析师' },
    description: { en: 'Site A only', 'zh-CN': '仅 A 站' }, actions: ['read', 'query'], metric_ids: ['m_used'], sites: ['North-A', 'North-B'],
  }],
  presets: [{ scenario_id: 'showcase_total', mode: 'offline_scenario', metric_id: 'm_used',
    title: { en: 'Total usage', 'zh-CN': '合计用电量' }, description: { en: 'Compare roles', 'zh-CN': '对比角色' } }],
};
afterEach(() => vi.unstubAllGlobals());

test('an absent bootstrap uses the regular manual connection', async () => {
  const transport = vi.fn().mockResolvedValue(new Response(null, { status: 404 }));
  vi.stubGlobal('fetch', transport);
  await expect(readDemo()).resolves.toBeNull();
  expect(transport).toHaveBeenCalledOnce();
  expect(transport).toHaveBeenCalledWith('/api/v1/demo/bootstrap', expect.objectContaining({ method: 'GET' }));
});

test('restore only an advertised actor and submit the same offline preset in both roles', () => {
  expect(chooseActor(demo, 'demo_analyst')).toBe('demo_analyst');
  expect(chooseActor(demo, 'owner1')).toBe('demo_editor');
  expect(presetSubmission(demo.presets[0], demo.workspace_id, 'en')).toMatchObject({
    workspace_id: demo.workspace_id, mode: 'offline_scenario', output_mode: 'dashboard',
    payload: { scenario_id: 'showcase_total' },
  });
});

test('each role gets a new CSRF token and its own catalog projection', async () => {
  const actors = ['demo_editor', 'demo_analyst', 'demo_editor'] as const;
  const transport = vi.fn();
  vi.stubGlobal('fetch', transport);
  for (const [index, actor] of actors.entries()) {
    const reduced = { ...catalog, allowed_metric_ids: actor === 'demo_analyst' ? ['m_used'] : ['m_used', 'm_rows'] };
    transport.mockResolvedValueOnce(Response.json({ actor_id: actor, csrf_token: 'csrf-' + index,
      workspace_id: demo.workspace_id, identity_mode: 'synthetic_demo' }));
    transport.mockResolvedValueOnce(Response.json(reduced));
    const { api, catalog: current } = await connectDemo(demo, actor);
    expect(api.csrf).toBe('csrf-' + index);
    expect(current.allowed_metric_ids).toEqual(reduced.allowed_metric_ids);
    expect(transport).toHaveBeenNthCalledWith(index * 2 + 1, '/api/v1/demo/session',
      expect.objectContaining({ body: JSON.stringify({ actor_id: actor }), method: 'POST' }));
  }
});

test('reject a response that attempts to attach an owner or different workspace', async () => {
  const transport = vi.fn().mockResolvedValue(Response.json({ actor_id: 'demo_editor', csrf_token: 'value',
    workspace_id: demo.workspace_id, identity_mode: 'local_owner' }));
  vi.stubGlobal('fetch', transport);
  await expect(connectDemo(demo, 'demo_editor')).rejects.toThrow('invalid_contract');
  expect(transport).toHaveBeenCalledOnce();
});


test('identity cancellation covers single-view reads and combines with each board slot signal', async () => {
  const identity = new AbortController(), slot = new AbortController();
  const transport = vi.fn().mockResolvedValueOnce(Response.json({})).mockResolvedValueOnce(Response.json({}));
  const api = new ApiClient('workspace1', '', transport); api.identitySignal = identity.signal;
  await api.dashboard('dashboard1'); await api.dashboard('dashboard2', undefined, slot.signal);
  const single = transport.mock.calls[0][1].signal as AbortSignal;
  const board = transport.mock.calls[1][1].signal as AbortSignal;
  expect(single.aborted).toBe(false); expect(board.aborted).toBe(false);
  identity.abort(); expect(single.aborted).toBe(true); expect(board.aborted).toBe(true);
});
