import type { ConversationStreamEvent } from './types'

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message)
  }
}

export function newIdempotencyKey(): string {
  const browserCrypto = globalThis.crypto
  if (typeof browserCrypto?.randomUUID === 'function') {
    return browserCrypto.randomUUID()
  }
  if (typeof browserCrypto?.getRandomValues !== 'function') {
    throw new Error('当前浏览器不支持安全随机数生成')
  }

  const bytes = browserCrypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (value) => value.toString(16).padStart(2, '0'))
  return [
    hex.slice(0, 4).join(''),
    hex.slice(4, 6).join(''),
    hex.slice(6, 8).join(''),
    hex.slice(8, 10).join(''),
    hex.slice(10, 16).join(''),
  ].join('-')
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !(init.body instanceof FormData)) {
    headers.set('content-type', 'application/json')
  }
  const response = await fetch(path, {
    ...init,
    headers,
    credentials: 'include',
  })
  if (!response.ok) {
    const payload = (await response.json().catch(() => ({}))) as { detail?: string }
    throw new ApiError(response.status, payload.detail ?? `请求失败 (${response.status})`)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function post<T>(path: string, body?: unknown, headers?: HeadersInit): Promise<T> {
  return api<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
    headers,
  })
}

export async function postEventStream(
  path: string,
  body: unknown,
  onEvent: (event: ConversationStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
    credentials: 'include',
    signal,
  })
  if (!response.ok) {
    const payload = (await response.json().catch(() => ({}))) as { detail?: string }
    throw new ApiError(response.status, payload.detail ?? `请求失败 (${response.status})`)
  }
  if (!response.body) throw new Error('浏览器不支持流式响应')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) break
      buffer += decoder.decode(chunk.value, { stream: true })
      buffer = consumeSseFrames(buffer, onEvent)
    }
    consumeSseFrames(buffer + decoder.decode(), onEvent)
  } finally {
    reader.releaseLock()
  }
}

export function subscribeEventStream(
  path: string,
  onEvent: (event: ConversationStreamEvent) => void,
): () => void {
  const source = new EventSource(path, { withCredentials: true })
  source.addEventListener('conversation.event', (message) => {
    if (!(message instanceof MessageEvent)) return
    const event = parseStreamEvent(message.data)
    if (event) onEvent(event)
  })
  return () => source.close()
}

export function consumeSseFrames(
  input: string,
  onEvent: (event: ConversationStreamEvent) => void,
): string {
  const frames = input.split(/\r?\n\r?\n/)
  const remainder = frames.pop() ?? ''
  for (const frame of frames) {
    const data = frame
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n')
    const event = parseStreamEvent(data)
    if (event) onEvent(event)
  }
  return remainder
}

function parseStreamEvent(value: unknown): ConversationStreamEvent | null {
  if (typeof value !== 'string' || !value) return null
  try {
    const parsed = JSON.parse(value) as ConversationStreamEvent
    return parsed.schema_version === 'conversation-stream.event.v1' ? parsed : null
  } catch {
    return null
  }
}
