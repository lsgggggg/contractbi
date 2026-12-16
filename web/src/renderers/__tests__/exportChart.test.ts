import { readFileSync } from 'node:fs';
import { createServer as createHttpServer, type Server } from 'node:http';
import { stripTypeScriptTypes } from 'node:module';
import { resolve } from 'node:path';
import { afterEach, expect, test, vi } from 'vitest';
import { chromium, type Browser } from '@playwright/test';
import { exportDimensions, exportPng, exportSvg, MAX_EXPORT_PIXELS, MAX_EXPORT_SIDE } from '../exportChart';

const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60"><rect width="120" height="60" fill="#536f80"/></svg>';
const instance = { renderToSVGString: () => svg, getWidth: () => 120, getHeight: () => 60 };
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

function mockDom(failure?: 'decode' | 'context' | 'encode' | 'click') {
  const blobs: Blob[] = [], revoked: string[] = [], sources: string[] = [];
  const canvas = { width: 0, height: 0, getContext: () => failure === 'context' ? null : { drawImage: vi.fn() },
    toBlob: (cb: BlobCallback) => cb(failure === 'encode' ? null : new Blob(['png'], { type: 'image/png' })) };
  const link = { href: '', download: '', click: () => { if (failure === 'click') throw new Error('click_failed'); }, remove: vi.fn() };
  vi.stubGlobal('URL', { createObjectURL: (blob: Blob) => { blobs.push(blob); return 'blob:' + blobs.length; },
    revokeObjectURL: (url: string) => revoked.push(url) });
  vi.stubGlobal('document', { createElement: (tag: string) => tag === 'canvas' ? canvas : link, body: { append: vi.fn() } });
  vi.stubGlobal('Image', class {
    onload?: () => void; onerror?: () => void;
    set src(value: string) { sources.push(value); queueMicrotask(() => failure === 'decode' ? this.onerror?.() : this.onload?.()); }
  });
  return { blobs, revoked, sources, canvas, link };
}
test('SVG download has its actual MIME, signature, suffix and revokes URL', async () => {
  vi.useFakeTimers(); const dom = mockDom();
  const blob = exportSvg(instance, 'energy.png');
  expect(blob.type).toBe('image/svg+xml;charset=utf-8'); expect(await blob.text()).toBe(svg);
  expect(dom.link.download).toBe('energy.svg'); expect(dom.link.remove).toHaveBeenCalled();
  vi.runAllTimers(); expect(dom.revoked).toEqual(['blob:1']);
});
test('PNG uses the SVG data-URL source, bounded 2x rasterization and releases download URL and canvas', async () => {
  vi.useFakeTimers(); const dom = mockDom();
  const blob = await exportPng(instance, 'energy.svg');
  expect(dom.sources[0]).toBe('data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg));
  expect(blob.type).toBe('image/png'); expect(dom.link.download).toBe('energy.png');
  expect(dom.canvas.width).toBe(0); expect(dom.canvas.height).toBe(0);
  vi.runAllTimers(); expect(dom.revoked).toEqual(['blob:1']);
});
for (const [failure, error] of [['decode', 'svg_decode_failed'], ['context', 'canvas_unavailable'],
  ['encode', 'png_encode_failed'], ['click', 'click_failed']] as const)
  test('PNG failure cleans up ' + failure, async () => {
    vi.useFakeTimers(); const dom = mockDom(failure);
    await expect(exportPng(instance, 'energy')).rejects.toThrow(error);
    vi.runAllTimers();
    if (failure === 'click') expect(dom.revoked).toEqual(['blob:1']);
    else expect(dom.revoked).toEqual([]);
    expect(dom.canvas.width).toBe(0); expect(dom.canvas.height).toBe(0);
  });
for (const size of [[0, 10], [-1, 2], [Infinity, 2], [2, NaN]])
  test('rejects invalid export size ' + size, () => expect(() => exportDimensions(...size as [number, number])).toThrow('invalid_export_size'));
test('export dimensions keep 2x by default and obey both side and area bounds', () => {
  expect(exportDimensions(120, 60)).toEqual({ width: 240, height: 120 });
  for (const [width, height] of [[10000, 10000], [1e7, 100], [100, 1e7], [.1, .1]]) {
    const size = exportDimensions(width, height);
    expect(size.width).toBeLessThanOrEqual(MAX_EXPORT_SIDE); expect(size.height).toBeLessThanOrEqual(MAX_EXPORT_SIDE);
    expect(size.width * size.height).toBeLessThanOrEqual(MAX_EXPORT_PIXELS);
  }
});

test('real browser downloads a real SVG and a PNG with PNG signature and expected IHDR dimensions', async () => {
  let server: Server | undefined, browser: Browser | undefined;
  try {
    const js = stripTypeScriptTypes(readFileSync(resolve(process.cwd(), 'src/renderers/exportChart.ts'), 'utf8'));
    server = createHttpServer((req, res) => {
      if (req.url === '/exportChart.js') {
        res.setHeader('Content-Type', 'text/javascript; charset=utf-8');
        res.end(js);
        return;
      }
      res.setHeader('Content-Type', 'text/html; charset=utf-8');
      res.end('<!doctype html><html><body><script type="module">import * as exporter from "/exportChart.js"; window.__exportChart = exporter;</script></body></html>');
    });
    await new Promise<void>(ok => server!.listen(0, '127.0.0.1', ok));
    const address = server.address();
    if (!address || typeof address === 'string') throw new Error('server_address_unavailable');
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage();
    await page.goto(`http://127.0.0.1:${address.port}/`);
    await page.waitForFunction(() => Boolean((window as unknown as { __exportChart?: unknown }).__exportChart));
    const [svgDownload, svgResult] = await Promise.all([
      page.waitForEvent('download'),
      page.evaluate(async source => {
        const exporter = (window as unknown as { __exportChart: typeof import('../exportChart') }).__exportChart;
        const chart = { renderToSVGString: () => source, getWidth: () => 120, getHeight: () => 60 };
        const blob = exporter.exportSvg(chart, 'energy');
        return { type: blob.type, text: await blob.text() };
      }, svg),
    ]);
    expect(svgDownload.suggestedFilename()).toBe('energy.svg');
    expect(svgResult.text).toBe(svg); expect(svgResult.type).toContain('image/svg+xml');
    const [download, png] = await Promise.all([
      page.waitForEvent('download'),
      page.evaluate(async source => {
        const exporter = (window as unknown as { __exportChart: typeof import('../exportChart') }).__exportChart;
        const blob = await exporter.exportPng({ renderToSVGString: () => source, getWidth: () => 120, getHeight: () => 60 }, 'energy');
        return { type: blob.type, bytes: Array.from(new Uint8Array(await blob.arrayBuffer())) };
      }, svg),
    ]);
    expect(download.suggestedFilename()).toBe('energy.png'); expect(png.type).toBe('image/png');
    const data = Buffer.from(png.bytes);
    expect([...data.subarray(0, 8)]).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
    expect(data.toString('ascii', 12, 16)).toBe('IHDR');
    expect(data.readUInt32BE(16)).toBe(240); expect(data.readUInt32BE(20)).toBe(120);
    const stream = await download.createReadStream(), chunks: Buffer[] = [];
    for await (const chunk of stream!) chunks.push(Buffer.from(chunk));
    expect(Buffer.concat(chunks)).toEqual(data);
  } finally {
    await browser?.close();
    if (server) await new Promise<void>(ok => server!.close(() => ok()));
  }
}, 30000);
