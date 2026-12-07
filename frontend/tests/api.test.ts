import { describe, expect, it, vi } from 'vitest';
import { api, readChatStream } from '../src/api';

function stream(...parts: Uint8Array[]) {
  return new ReadableStream({
    start(controller) {
      parts.forEach((part) => controller.enqueue(part));
      controller.close();
    },
  });
}

describe('verified event stream', () => {
  it('reads split UTF-8 and CRLF frames and returns the final result', async () => {
    const bytes = new TextEncoder().encode(
      'event: token\r\ndata: {"text":"Rain …"}\r\n\r\n' +
      'event: result\ndata: {"run_id":"fixture","outcome":"APPROVED"}\n\n',
    );
    const continuation = bytes.indexOf(226) + 1;
    const tokens: string[] = [];
    const result = await readChatStream(
      stream(bytes.slice(0, continuation), bytes.slice(continuation, -1), bytes.slice(-1)),
      (text) => tokens.push(text),
    );
    expect(tokens).toEqual(['Rain …']);
    expect(result.run_id).toBe('fixture');
  });

  it('requires the final verification event', async () => {
    const body = new TextEncoder().encode('event: token\ndata: {"text":"Partial"}\n\n');
    await expect(readChatStream(stream(body), vi.fn())).rejects.toThrow('before a verified result');
  });
});

describe('replay cache', () => {
  it('falls back to saved real data only when the API is unavailable in demo mode', async () => {
    const dataset = { states: [{ id: 'kerala', name: 'Kerala', districts: [] }] };
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(dataset)))
      .mockRejectedValue(new TypeError('offline'));
    vi.stubGlobal('fetch', fetch);
    const { signal } = new AbortController();
    expect(await api.regions(true, signal)).toEqual({ data: dataset, saved: false });
    expect(await api.regions(true, signal)).toEqual({ data: dataset, saved: true });
    await expect(api.regions(false, signal)).rejects.toThrow('unreachable');
  });

  it('reports HTTP validation errors without masking them with a replay', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response('{"states":[]}'))
      .mockResolvedValueOnce(new Response('{"error":{"message":"Bad request"}}', {
        status: 422, headers: { 'X-Request-ID': 'request-1' },
      }));
    vi.stubGlobal('fetch', fetch);
    const { signal } = new AbortController();
    await api.regions(true, signal);
    await expect(api.regions(true, signal)).rejects.toMatchObject({
      status: 422, requestId: 'request-1', message: 'Bad request',
    });
  });
});
