// @vitest-environment node

import { expect, test, vi } from 'vitest'
import type { AgentEvent } from '../../domain/agent'
import { createMechanicApi } from './mechanicApi'
import { parseAgentEvents } from './sse'

const encoder = new TextEncoder()
const errorEvent = { event: 'error', data: { message: 'Сервис недоступен.' } }
const doneEvent = { event: 'done', data: { rounds: 1, usage: { prompt: 10, completion: 2, cached_tokens: 0, cost: null } } }

function frame({ event, data }: { event: string; data: object }) {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
}

function streamFrom(...chunks: (string | Uint8Array)[]) {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(typeof chunk === 'string' ? encoder.encode(chunk) : chunk)
      controller.close()
    },
  })
}

async function collect(events: AsyncIterable<AgentEvent>) {
  const result: AgentEvent[] = []
  for await (const event of events) result.push(event)
  return result
}

test('собирает событие, разделители CRLF и символ UTF-8 из нескольких чанков', async () => {
  const message = encoder.encode('Сервис недоступен.')
  const stream = streamFrom(
    ': heartbeat\r\nevent: er',
    'ror\r',
    '\ndata: {\r\ndata: "message": "',
    message.subarray(0, 1),
    message.subarray(1),
    '"}\r\n\r',
    '\n',
  )

  expect(await collect(parseAgentEvents(stream))).toEqual([errorEvent])
  expect(stream.locked).toBe(false)
})

test('выдаёт события из одного чанка по порядку, включая error и done', async () => {
  const started = { event: 'tool_started', data: { tool: 'get_diagnosis' } }
  const unknown = { event: 'extension', data: { value: 1 } }
  const stream = streamFrom(frame(started) + frame(unknown) + frame(errorEvent) + frame(doneEvent))

  expect(await collect(parseAgentEvents(stream))).toEqual([started, errorEvent, doneEvent])
})

test('передаёт предложения запчастей отдельным событием', async () => {
  const offers: AgentEvent = {
    event: 'parts_offers',
    data: {
      designation: '236-1003014-И3',
      offers: [{ title: 'Головка цилиндров', url: 'https://shop.example/part', domain: 'shop.example', snippet: 'В сборе' }],
    },
  }
  expect(await collect(parseAgentEvents(streamFrom(frame(offers) + frame(doneEvent))))).toEqual([offers, doneEvent])
})

test('разбирает поток, использующий только CR, и отбрасывает незавершённое событие', async () => {
  const complete = frame(errorEvent).replaceAll('\n', '\r')
  expect(await collect(parseAgentEvents(streamFrom(complete)))).toEqual([errorEvent])
  expect(await collect(parseAgentEvents(streamFrom(complete.slice(0, -1))))).toEqual([])
})

test.each(['{', 'null', '[]'])('возвращает ошибку разбора некорректного data %s', async (data) => {
  const stream = streamFrom(`event: error\ndata: ${data}\n\n`)
  await expect(collect(parseAgentEvents(stream))).rejects.toThrow('некорректное событие чата')
  expect(stream.locked).toBe(false)
})

test('чат отправляет POST с cookie и AbortSignal и завершает чтение после done', async () => {
  const cancel = vi.fn()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(frame(errorEvent) + frame(doneEvent)))
    },
    cancel,
  })
  const fetcher = vi.fn().mockResolvedValue(new Response(stream, {
    headers: { 'Content-Type': 'text/event-stream; charset=UTF-8' },
  }))
  const api = createMechanicApi(fetcher)
  const { signal } = new AbortController()
  const request = { vehicle_id: '01', session_id: '02', message: 'Что показала проверка?', draft_requested: false }

  expect(await collect(api.chat(request, signal))).toEqual([errorEvent, doneEvent])
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/chat', expect.objectContaining({
    method: 'POST', credentials: 'include', body: JSON.stringify(request), signal,
  }))
  const headers = new Headers(fetcher.mock.calls[0][1].headers)
  expect(headers.get('Accept')).toBe('text/event-stream')
  expect(headers.get('Content-Type')).toBe('application/json')
  expect(cancel).toHaveBeenCalledTimes(1)
})

test('чат сообщает о закрытии соединения до done', async () => {
  const response = new Response(streamFrom(frame(errorEvent)), { headers: { 'Content-Type': 'text/event-stream' } })
  const api = createMechanicApi(vi.fn().mockResolvedValue(response))
  const events = api.chat({ vehicle_id: '01', session_id: '02', message: 'Что показала проверка?' })[Symbol.asyncIterator]()

  expect(await events.next()).toEqual({ value: errorEvent, done: false })
  await expect(events.next()).rejects.toThrow('Поток чата прервался')
})
