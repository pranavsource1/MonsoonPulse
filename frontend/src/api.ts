import type { Alerts, AuditRecord, Evaluation, Persona, Regions, RunResult } from './types';

const base = (import.meta.env.VITE_API_BASE || '/api/v1').replace(/\/+$/, '');
export const replayDate = import.meta.env.VITE_DEMO_ISSUE_DATE || '2021-08-01';

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly requestId?: string) {
    super(message);
    this.name = 'ApiError';
  }
}

async function checkResponse(response: Response) {
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  const message = body?.error?.message || 'The weather API returned HTTP ' + response.status + '.';
  throw new ApiError(message, response.status, response.headers.get('X-Request-ID') || undefined);
}

async function request(path: string, init: RequestInit) {
  let response: Response;
  try {
    response = await fetch(base + path, init);
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError('The weather API is unreachable. Start the backend and try again.', 0);
  }
  return checkResponse(response);
}

export type ApiResult<T> = { data: T; saved: boolean };

async function replayable<T>(
  path: string, init: RequestInit, useReplay: boolean,
): Promise<ApiResult<T>> {
  const key = 'monsoon-replay-v1:' + base + path + (init.body || '');
  try {
    const response = await request(path, init);
    const data: T = await response.json();
    if (useReplay) {
      try {
        localStorage.setItem(key, JSON.stringify(data));
      } catch {
        // Weather requests still work with browser storage disabled or full.
      }
    }
    return { data, saved: false };
  } catch (error) {
    if (useReplay && !init.signal?.aborted && error instanceof ApiError &&
      (error.status === 0 || error.status >= 500)) {
      try {
        const snapshot = localStorage.getItem(key);
        if (snapshot) return { data: JSON.parse(snapshot), saved: true };
      } catch {
        // Fall through to the original API error.
      }
    }
    throw error;
  }
}

function dated(path: string, issue: string | undefined, state?: string) {
  const query = new URLSearchParams();
  if (issue) query.set('issue_date', issue);
  if (state) query.set('state', state);
  return query.size ? path + '?' + query : path;
}

function regionPath(region: string) {
  return region.split('/').map(encodeURIComponent).join('/');
}

export const api = {
  regions(demo: boolean, signal: AbortSignal) {
    return replayable<Regions>('/regions', { signal }, demo);
  },
  weather(kind: 'status' | 'forecast', region: string, issue: string | undefined, signal: AbortSignal) {
    return replayable<RunResult>(dated('/' + kind + '/' + regionPath(region), issue), { signal }, !!issue);
  },
  alerts(state: string, issue: string | undefined, signal: AbortSignal) {
    return replayable<Alerts>(dated('/alerts', issue, state), { signal }, !!issue);
  },
  advisory(region: string, persona: Persona, issue: string | undefined, signal: AbortSignal) {
    return replayable<RunResult>('/advisory', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ region, persona, issue_date: issue }), signal,
    }, !!issue);
  },
  run(id: string, signal: AbortSignal) {
    return request('/runs/' + encodeURIComponent(id), { signal }).then(
      async (response): Promise<AuditRecord> => response.json(),
    );
  },
  evaluation(demo: boolean, signal: AbortSignal) {
    return replayable<Evaluation>('/evaluation', { signal }, demo);
  },
};

export async function readChatStream(
  body: ReadableStream<Uint8Array>, onToken: (value: string) => void,
): Promise<RunResult> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let pending = '';
  let result: RunResult | undefined;
  try {
    while (true) {
      const { value, done } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      const events = pending.split(/\r?\n\r?\n/);
      pending = events.pop() || '';
      for (const event of events) {
        const lines = event.split(/\r?\n/);
        const kind = lines.find((line) => line.startsWith('event:'))?.slice(6).trim();
        const payload = lines.filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).replace(/^ /, '')).join('\n');
        if (kind === 'token') onToken((JSON.parse(payload) as { text: string }).text);
        if (kind === 'result') result = JSON.parse(payload) as RunResult;
      }
      if (done) break;
    }
  } finally {
    reader.releaseLock();
  }
  if (!result) throw new ApiError('The chat connection ended before a verified result arrived.', 0);
  return result;
}

export async function chat(
  message: string, issue: string | undefined, persona: Persona,
  onToken: (text: string) => void, signal: AbortSignal, contextRegion?: string,
) {
  const response = await request('/chat', {
    method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify({ message, issue_date: issue, persona, context_region: contextRegion }), signal,
  });
  if (!response.body || !response.headers.get('Content-Type')?.startsWith('text/event-stream')) {
    throw new ApiError('The weather API did not open a chat stream.', 0);
  }
  return readChatStream(response.body, onToken);
}
