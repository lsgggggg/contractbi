import { ApiError, localError } from './client';
import type { TaskEvent } from './types';

export class EventCursor {
  private seen = new Map<number, string>();
  last = 0;
  constructor(readonly job: string) {}
  accept(event: TaskEvent) {
    if (event.job_id !== this.job || !Number.isSafeInteger(event.seq) || event.seq < 1) throw localError('invalid_contract');
    const body = JSON.stringify(event), old = this.seen.get(event.seq);
    if (old && old !== body) throw localError('invalid_contract');
    if (event.seq <= this.last) return false;
    this.seen.set(event.seq, body); this.last = event.seq; return true;
  }
}
export class EventFrames {
  private buffer = '';
  push(chunk: string): { event: string; id: string; data: string }[] {
    this.buffer += chunk;
    this.buffer = this.buffer.replace(/\r\n/g, '\n');
    if (this.buffer.length > 1024 * 1024) throw localError('resource_limit');
    const blocks = this.buffer.split('\n\n'); this.buffer = blocks.pop() ?? '';
    return blocks.flatMap(block => {
      let event = 'message', id = ''; const data: string[] = [];
      for (const line of block.split('\n')) {
        const colon = line.indexOf(':'); if (colon < 0) continue;
        const field = line.slice(0, colon), value = line.slice(colon + 1).replace(/^ /, '');
        if (field === 'event') event = value;
        if (field === 'id') id = value;
        if (field === 'data') data.push(value);
      }
      return data.length ? [{ event, id, data: data.join('\n') }] : [];
    });
  }
}
export async function consumeEvents(response: Response, cursor: EventCursor, receive: (event: TaskEvent) => Promise<void> | void) {
  if (!response.ok) {
    if (response.status === 403 || response.status === 404) throw localError('access_denied');
    throw localError('not_ready');
  }
  if (!response.body || !response.headers.get('content-type')?.startsWith('text/event-stream')) throw localError('invalid_contract');
  const reader = response.body.getReader(), decoder = new TextDecoder(), frames = new EventFrames();
  try {
    while (true) {
      const { value, done } = await reader.read(); if (done) break;
      for (const frame of frames.push(decoder.decode(value, { stream: true }))) {
        if (frame.event === 'error') throw localError('access_denied');
        if (frame.event !== 'task') continue;
        let event: TaskEvent;
        try { event = JSON.parse(frame.data); } catch { throw localError('invalid_contract'); }
        if (frame.id !== String(event.seq)) throw localError('invalid_contract');
        if (cursor.accept(event)) await receive(event);
      }
    }
  } finally { await reader.cancel().catch(() => undefined); reader.releaseLock(); }
}
export async function followEvents(path: string, cursor: EventCursor, signal: AbortSignal,
  receive: (event: TaskEvent) => Promise<void>, transport: typeof fetch = fetch) {
  let failures = 0;
  while (!signal.aborted && failures < 4) {
    try {
      const response = await transport(path, { headers: { Accept: 'text/event-stream', 'Last-Event-ID': String(cursor.last) },
        credentials: 'same-origin', cache: 'no-store', signal });
      await consumeEvents(response, cursor, receive);
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof ApiError && ['access_denied', 'invalid_contract'].includes(error.info.code)) throw error;
    }
    failures++;
    await new Promise<void>(resolve => {
      const timer = setTimeout(resolve, Math.min(500 * 2 ** failures, 4000));
      signal.addEventListener('abort', () => { clearTimeout(timer); resolve(); }, { once: true });
    });
  }
  if (!signal.aborted) throw localError('not_ready');
}
