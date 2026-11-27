import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { AdminRequest, AdminRequestDetail, AdminSignal } from '../domain/admin'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { App } from './App'

const row: AdminRequest = {
  id: 17, ts: '2026-11-27T11:00:00Z', login: 'mechanic-demo', vehicle_id: 'T792HO98',
  garage_no: 'Г-104', engine_model: 'ЯМЗ-236М2', question: 'В каком разделе сверить условие проверки?',
  session_id: 'S-0043', status: 'not_found', answer_kind: 'direct', latency_ms: 679,
  tokens_in: 126, tokens_out: 18, cached_tokens: 0, cost: '0.00019', round_count: 1,
  tool_count: 1, has_error: false, interrupted: false, draft_id: null, ticket_id: null,
}
const openSignal: AdminSignal = {
  ...row, id: '17:not_found', request_id: 17, type: 'not_found', reason: 'Подтверждённый ответ отсутствует.',
  state: 'open', resolution: null,
}
const detail: AdminRequestDetail = {
  ...row,
  answer: { sections: { answer: 'Сохранённый ответ помощника.', checks: { steps: [{ text: 'Проведите осмотр.' }] } } },
  sources: [{ designation: '236-3902150-Б РЭ', pdf_page: 19 }],
  error: null, error_detail: null,
  rounds: [{
    number: 1, at_ms: 10, latency_ms: 9, usage: { prompt: 126, completion: 18, cached_tokens: 0, cost: null },
    tool_choice: 'auto', prompt_hash: 'hash', error: null, error_detail: null, attempts: [],
    reasoning: 'Проверяю применимость инструкции.', reasoning_field: 'reasoning',
    tool_calls: [{ id: 'call-1', name: 'search_manual', arguments: '{"query":"проверка"}', result: '{"count":1}' }],
  }],
  events: [{ name: 'verifier', round: 1, at_ms: 15, data: '{"removed_numbers":[]}' }],
}

function openAdmin(path: string) {
  let resolved: AdminSignal | undefined
  window.history.replaceState(null, '', path)
  const fetcher = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const url = new URL(String(input), window.location.origin)
    if (url.pathname === '/api/auth/me') return Response.json({ login: 'admin', role: 'admin', consent_granted: true })
    if (url.pathname === '/api/admin/signals') {
      return Response.json(url.searchParams.get('state') === 'resolved'
        ? (resolved ? [resolved] : [])
        : (resolved ? [] : [openSignal]))
    }
    if (url.pathname === '/api/admin/signals/17%3Anot_found/resolve') {
      if (options?.method !== 'POST') return Response.json({}, { status: 405 })
      const { note } = JSON.parse(String(options.body))
      resolved = {
        ...openSignal, state: 'resolved',
        resolution: { login: 'admin', resolved_at: '2026-11-27T12:00:00Z', note },
      }
      return Response.json(resolved.resolution)
    }
    if (url.pathname === '/api/admin/requests') return Response.json([row])
    if (url.pathname === '/api/admin/requests/17') return Response.json(detail)
    if (url.pathname === '/api/admin/summary') {
      return Response.json({
        counts: { not_found: 1 },
        top_vehicles: [{ key: row.vehicle_id, requests: 1, signals: 1 }],
        top_mechanics: [{ key: row.login, requests: 1, signals: 1 }],
        top_vehicles_by_signals: [{ key: row.vehicle_id, requests: 1, signals: 1 }],
        top_mechanics_by_signals: [{ key: row.login, requests: 1, signals: 1 }],
      })
    }
    return Response.json({}, { status: 404 })
  })
  render(<App api={createMechanicApi(fetcher)} />)
  return fetcher
}

afterEach(cleanup)

test('сигналы открываются по умолчанию и после отметки переходят в разобранные', async () => {
  const fetcher = openAdmin('/admin')
  expect(await screen.findByRole('heading', { name: 'Сигналы' })).toBeTruthy()
  expect(await screen.findByText('ЯМЗ-236М2')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Разобрано' }))
  fireEvent.change(screen.getByLabelText('Заметка (необязательно)'), { target: { value: 'Уточнили по бюллетеню.' } })
  fireEvent.click(screen.getByRole('button', { name: 'Сохранить отметку' }))
  expect(await screen.findByText('Открытых сигналов нет.')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith('/api/admin/signals/17%3Anot_found/resolve', expect.objectContaining({
    method: 'POST', body: '{"note":"Уточнили по бюллетеню."}',
  }))
  fireEvent.click(screen.getByRole('button', { name: 'Разобранные' }))
  expect(await screen.findByText('Уточнили по бюллетеню.')).toBeTruthy()
})

test('журнал передаёт фильтры и открывает ответ, источники, инструменты и рассуждение', async () => {
  const fetcher = openAdmin('/admin/requests')
  await screen.findByRole('heading', { name: 'Журнал запросов' })
  fireEvent.change(screen.getByLabelText('Машина'), { target: { value: row.vehicle_id } })
  fireEvent.change(screen.getByLabelText('Механик'), { target: { value: row.login } })
  fireEvent.change(screen.getByLabelText('Статус'), { target: { value: 'not_found' } })
  fireEvent.change(screen.getByLabelText('Дата с'), { target: { value: '2026-11-26' } })
  fireEvent.change(screen.getByLabelText('Дата по'), { target: { value: '2026-11-27' } })
  fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }))
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith(
    '/api/admin/requests?vehicle_id=T792HO98&login=mechanic-demo&date_from=2026-11-26&date_to=2026-11-27&status=not_found&offset=0&limit=30',
    expect.anything(),
  ))
  fireEvent.click(await screen.findByRole('link', { name: row.question }))
  expect(await screen.findByRole('heading', { name: 'Запрос № 17' })).toBeTruthy()
  expect(await screen.findByText('Сохранённый ответ помощника.')).toBeTruthy()
  expect(screen.getByText('236-3902150-Б РЭ · стр. 19')).toBeTruthy()
  const reasoning = screen.getByText('Рассуждение модели').closest('details')
  expect(reasoning?.open).toBe(false)
  fireEvent.click(screen.getByText('Рассуждение модели'))
  expect(screen.getByText('Проверяю применимость инструкции.')).toBeTruthy()
  expect(screen.getByText('search_manual')).toBeTruthy()
  expect(screen.getByText('{"count":1}')).toBeTruthy()
  expect(screen.getByText('{"removed_numbers":[]}')).toBeTruthy()
})

test('сводка показывает счётчики и топы за выбранный период', async () => {
  const fetcher = openAdmin('/admin/summary')
  expect(await screen.findByRole('heading', { name: 'Машины по числу запросов' })).toBeTruthy()
  expect(screen.getByText('В руководстве нет ответа')).toBeTruthy()
  expect(screen.getByText(row.login)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'По сигналам' }))
  expect(screen.getByRole('heading', { name: 'Машины по числу сигналов' })).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Дата по'), { target: { value: '2026-11-27' } })
  fireEvent.click(screen.getByRole('button', { name: 'Показать за период' }))
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith('/api/admin/summary?date_to=2026-11-27', expect.anything()))
})
