import type { AgentEvent } from '../../domain/agent'

const eventNames: Record<AgentEvent['event'], true> = {
  tool_started: true,
  delta: true,
  verdict: true,
  injection_warning: true,
  parts_offers: true,
  ticket_draft: true,
  answer: true,
  error: true,
  done: true,
}

function decodeEvent(event: string, lines: string[]): AgentEvent | undefined {
  if (lines.length === 0 || !Object.hasOwn(eventNames, event)) return

  try {
    const data: unknown = JSON.parse(lines.join('\n'))
    if (data !== null && typeof data === 'object' && !Array.isArray(data)) {
      // Поля JSON для каждого имени заданы контрактом событий backend.
      return { event, data } as AgentEvent
    }
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error
  }
  throw new Error('Сервер прислал некорректное событие чата.')
}

export async function* parseAgentEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<AgentEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  let skipLeadingLf = false
  let event = ''
  let data: string[] = []

  try {
    for (;;) {
      const chunk = await reader.read()
      const text = chunk.done ? decoder.decode() : decoder.decode(chunk.value, { stream: true })
      if (!text && !chunk.done) continue
      // CR завершает строку сразу, даже если следующий LF придёт другим чанком.
      pending += skipLeadingLf && text.startsWith('\n') ? text.slice(1) : text
      skipLeadingLf = text.endsWith('\r')
      let start = 0
      for (const end of pending.matchAll(/\r\n?|\n/g)) {
        const line = pending.slice(start, end.index)
        start = end.index + end[0].length
        if (line === '') {
          const decoded = decodeEvent(event, data)
          event = ''
          data = []
          if (decoded) yield decoded
          continue
        }

        const colon = line.indexOf(':')
        const field = colon === -1 ? line : line.slice(0, colon)
        const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
        if (field === 'event') event = value
        if (field === 'data') data.push(value)
      }
      if (chunk.done) return
      pending = pending.slice(start)
    }
  } finally {
    // При разрыве потока сохраняем исходную ошибку чтения.
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}
