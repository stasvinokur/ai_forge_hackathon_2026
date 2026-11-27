import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { VehicleHistory } from '../domain/vehicle'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { TrendChart } from '../presentation/components/TrendChart'
import { App } from './App'
import { costsFixture } from './costsFixtures'
import { fleetFixture, priorityVehicle } from './fleetFixtures'

function openPage(path = '/fleet', options?: Parameters<typeof fleetFixture>[0], costs = Response.json(costsFixture())) {
  window.history.replaceState(null, '', path)
  const fixture = fleetFixture(options)
  const fetcher = vi.fn(async (url: RequestInfo | URL) => url === '/api/costs' ? costs.clone() : fixture.response(String(url)))
  render(<App api={createMechanicApi(fetcher)} />)
  return { fixture, fetcher, requests: () => fetcher.mock.calls.map(([url]) => String(url)).filter((url) => url !== '/api/audit/pageview').toSorted() }
}

afterEach(cleanup)

test('выбор машины показывает код и показатель из единственного запроса списка', async () => {
  const { requests } = openPage('/mechanic', { role: 'mechanic' })
  const list = within(await screen.findByRole('list', { name: 'Машины' }))

  const card = within(await list.findByRole('link', { name: /О 263 СН 47/ }))
  expect(list.getAllByRole('link')).toHaveLength(50)
  expect(card.getByText('F02 · 0,92')).toBeTruthy()
  expect(within(list.getByRole('link', { name: /С 100 СС 98/ })).getByText('0,00')).toBeTruthy()
  expect(requests()).toEqual(['/api/auth/me', '/api/vehicles'])
})

test('сводка показывает счётчики, порядок и динамику парка из одного запроса списка', async () => {
  const { requests } = openPage()

  const quarantine = await screen.findByRole('button', { name: 'Карантин 11', description: 'Дефектовка до выпуска в рейс' })
  expect(within(quarantine).getByText('Дефектовка до выпуска в рейс')).toBeTruthy()
  expect(screen.getByText('Парк сегодня')).toBeTruthy()
  expect(screen.getByText('20.11.2026').getAttribute('datetime')).toBe(priorityVehicle.last_checked_at)
  expect(screen.getByRole('img', { name: 'Доли парка: норма 25, требует внимания 14, карантин 11, есть заявка 0' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Норма 25' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Требует внимания 14' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Есть заявка 0' })).toBeTruthy()
  const list = within(screen.getByRole('list', { name: 'Приоритетный список' }))
  const links = list.getAllByRole('link')
  expect(links).toHaveLength(50)
  const first = within(list.getAllByRole('listitem')[0])
  expect(links.slice(0, 2).map((link) => link.getAttribute('aria-label'))).toEqual(['O263CH47', 'A100AA98'])
  expect(first.getByRole('img', { name: 'Госномер О 263 СН 47' })).toBeTruthy()
  const trend = first.getByRole('img', { name: 'Динамика уровня отклонения: 0,39 → 0,66 → нет показателя → 0,75 → 0,92. Порог 0,5' })
  expect(trend.querySelectorAll('polyline')).toHaveLength(2)
  expect(first.getByText('F02 · 0,92')).toBeTruthy()
  expect(list.getAllByRole('listitem')[0].textContent).toContain(priorityVehicle.reason)
  expect(within(list.getAllByRole('listitem')[0]).getByText('отказ: двигатель ≈ 764 тыс. ₽')).toBeTruthy()
  expect(list.getAllByText(/^отказ:/)).toHaveLength(1)
  expect(first.getByText('Повторы кодов · F02')).toBeTruthy()
  expect(await first.findByText('≈ 15 000 ₽ детали')).toBeTruthy()
  expect(requests()).toEqual(['/api/auth/me', '/api/costs', '/api/fleet'])

  fireEvent.change(screen.getByLabelText('Двигатель'), { target: { value: 'ЯМЗ-536' } })

  await screen.findByRole('button', { name: 'Карантин 0' })
  expect(within(screen.getByRole('list', { name: 'Приоритетный список' })).getAllByRole('link')).toHaveLength(39)
  expect(requests()).toEqual(['/api/auth/me', '/api/costs', '/api/fleet'])
})

test('сводка по двигателю с прямой ссылки сохраняет сводные данные при 503 от затрат', async () => {
  const unavailable = Response.json({ detail: 'Цены ЕИС недоступны' }, { status: 503 })
  const { requests } = openPage('/fleet?engine_model=ЯМЗ-236М2', { needsToirCheck: true }, unavailable)

  const list = within(await screen.findByRole('list', { name: 'Приоритетный список' }))
  const card = within(list.getByRole('link', { name: priorityVehicle.vehicle_id }).closest('li')!)
  expect(list.getAllByRole('link')).toHaveLength(11)
  expect(card.getByText('Требует сверки с ТОиР')).toBeTruthy()
  expect(card.queryByText('Заявок нет')).toBeNull()
  expect(card.getByRole('img', { name: /^Динамика уровня отклонения/ })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Карантин 11' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Норма 0' })).toBeTruthy()
  expect(screen.queryByText(/≈ .* ₽ детали/)).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(requests()).toEqual(['/api/auth/me', '/api/costs', '/api/fleet'])
})

test('состояние «Есть заявка» показывает номер в сводке и карточке', async () => {
  const { fixture, fetcher, requests } = openPage()
  await screen.findByRole('button', { name: 'Есть заявка 0' })
  fireEvent.click(screen.getByRole('link', { name: 'Журнал агента' }))
  await screen.findByText('Почему упало давление масла?')
  fixture.createTicket()
  fetcher.mockClear()
  fireEvent.click(screen.getByRole('link', { name: 'Сводка парка' }))

  fireEvent.click(await screen.findByRole('button', { name: 'Есть заявка 1' }))
  expect(screen.getByRole('button', { name: 'Карантин 10' })).toBeTruthy()
  expect(await screen.findByText('Заявки · TKT-0042')).toBeTruthy()
  expect(screen.queryByText(/^отказ:/)).toBeNull()
  expect(requests()).toEqual(['/api/costs', '/api/fleet'])
  fireEvent.click(screen.getByRole('link', { name: priorityVehicle.vehicle_id }))
  const tickets = await screen.findByRole('region', { name: 'Заявки в ТОиР' })
  expect(within(tickets).getByText('TKT-0042')).toBeTruthy()
  expect(requests()).toEqual(['/api/costs', '/api/fleet', `/api/vehicles/${priorityVehicle.vehicle_id}/history`])
})

test('карточка по прямой ссылке берёт признак сверки из сводки и загружает историю', async () => {
  const { requests } = openPage(`/fleet/${priorityVehicle.vehicle_id}`, { needsToirCheck: true })

  const heading = await screen.findByRole('heading', { name: priorityVehicle.vehicle_id })
  expect(await within(heading.parentElement!).findByText('Требует сверки с ТОиР')).toBeTruthy()
  const tickets = within(screen.getByRole('region', { name: 'Заявки в ТОиР' }))
  expect(tickets.getByText('Результат отправки неизвестен, проверьте в ТОиР')).toBeTruthy()
  expect(tickets.queryByText('У машины пока нет заявок.')).toBeNull()
  expect(requests()).toEqual(['/api/auth/me', '/api/fleet', `/api/vehicles/${priorityVehicle.vehicle_id}/history`])
})

test('С4: фильтрует карантин, открывает историю и даёт главному механику перейти в рабочую карточку', async () => {
  const { requests } = openPage()
  fireEvent.click(await screen.findByRole('button', { name: 'Карантин 11' }))
  const links = within(screen.getByRole('list', { name: 'Приоритетный список' })).getAllByRole('link')
  expect(links).toHaveLength(11)
  expect(links[0].getAttribute('aria-label')).toBe(priorityVehicle.vehicle_id)
  fireEvent.click(links[0])

  const history = await screen.findByRole('table', { name: 'История проверок' })
  expect(screen.getByRole('link', { name: 'Сводка парка' }).getAttribute('aria-current')).toBe('page')
  expect(within(history).getByRole('columnheader', { name: 'Показатель' })).toBeTruthy()
  expect(history.textContent).not.toMatch(/\b(?:score|anomaly_score|signal_quality|check_failed)\b/i)
  expect(within(history).getByText('S-005')).toBeTruthy()
  expect(within(history).getByText('Сбой записи')).toBeTruthy()
  expect(screen.getByRole('figure', { name: 'Динамика показателя отклонения' })).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Журнал по машине' }).getAttribute('href')).toBe('/fleet/audit?vehicle=O263CH47')
  expect(requests()).toEqual(['/api/auth/me', '/api/costs', '/api/fleet', `/api/vehicles/${priorityVehicle.vehicle_id}/history`])

  fireEvent.click(screen.getByRole('link', { name: 'Открыть у механика' }))
  expect(await screen.findByRole('link', { name: 'Карточка в парке' })).toBeTruthy()
  expect(await screen.findByLabelText('Проверка')).toBeTruthy()
  expect(window.location.pathname).toBe('/mechanic/O263CH47')
  const diagnose = screen.getByRole<HTMLButtonElement>('button', { name: 'Получить результат диагностики' })
  await waitFor(() => expect(diagnose.disabled).toBe(false))
})

test('TrendChart рисует порог, серую зону и разрывает линию при сбое записи', async () => {
  const history: VehicleHistory = await fleetFixture().response('/api/vehicles/O263CH47/history').json()
  const { container } = render(<TrendChart trend={history.trend} />)

  expect(screen.getByText('Порог 0,5')).toBeTruthy()
  expect(screen.getByText('Серая зона 0,3–0,5')).toBeTruthy()
  expect(screen.getByText(/Сбой записи · S-003/)).toBeTruthy()
  expect(container.querySelector('.trend-threshold')).toBeTruthy()
  expect(container.querySelector('.trend-grey-zone')).toBeTruthy()
  expect(container.querySelectorAll('.trend-gap')).toHaveLength(1)
  const line = container.querySelector('.recharts-line-curve')?.getAttribute('d')
  expect(line?.match(/M/g)).toHaveLength(2)
  expect(container.querySelectorAll('.recharts-line-dot')).toHaveLength(4)
})

test('журнал показывает русские подписи, включая инструменты, единицы и запасную подпись', async () => {
  openPage('/fleet/audit', { auditHistory: [{ tools: ['search_parts', 'new_tool'], question: 'Где купить детали?' }] })

  expect(await screen.findAllByText('0,00001234')).toHaveLength(2)
  expect(screen.getAllByText('Стоимость, долл. США')).toHaveLength(3)
  const turns = screen.getByRole('list', { name: 'Ходы агента' })
  expect(within(turns).getByText('0')).toBeTruthy()
  expect(screen.getAllByText('Вход 120 · выход 35')).toHaveLength(3)
  expect(screen.getAllByText('425 мс')).toHaveLength(3)
  expect(screen.getAllByText('236-3902150-Б РЭ, стр. 248')).toHaveLength(3)
  expect(screen.getByText('Поиск запчастей, Неизвестный инструмент')).toBeTruthy()
  expect(turns.textContent).not.toMatch(/\b(?:USD|search_parts|new_tool|agent_turn)\b/)
  expect(screen.queryByText('Запись о входе')).toBeNull()
})

test('журнал загружает старые ходы по машине с фильтрами до пагинации', async () => {
  const plate = priorityVehicle.vehicle_id
  const auditHistory = [
    ...Array.from({ length: 110 }, (_, index) => ({ vehicle_id: 'A100AA98', question: `Другая машина, вопрос ${index + 1}` })),
    ...Array.from({ length: 20 }, (_, index) => ({ question: `Выбранная машина, вопрос ${index + 1}` })),
  ]
  const { fetcher } = openPage(`/fleet/audit?vehicle=${plate}`, { auditHistory })

  const list = within(await screen.findByRole('list', { name: 'Ходы агента' }))
  expect(list.getAllByRole('listitem')).toHaveLength(20)
  expect(list.getByText('Выбранная машина, вопрос 1')).toBeTruthy()
  expect(list.queryByText('Почему упало давление масла?')).toBeNull()
  expect(fetcher).toHaveBeenCalledWith(`/api/audit?offset=0&limit=20&vehicle_id=${plate}&event=agent_turn`, expect.anything())

  fireEvent.click(screen.getByRole('button', { name: 'Показать ещё' }))
  expect(await list.findByText('Почему упало давление масла?')).toBeTruthy()
  expect(list.getAllByRole('listitem')).toHaveLength(21)
  expect(screen.queryByRole('button', { name: 'Показать ещё' })).toBeNull()
  expect(fetcher).toHaveBeenCalledWith(`/api/audit?offset=20&limit=20&vehicle_id=${plate}&event=agent_turn`, expect.anything())

  fireEvent.change(screen.getByLabelText('Машина'), { target: { value: 'A100AA98' } })
  expect(await screen.findByText('Другая машина, вопрос 1')).toBeTruthy()
  expect(screen.queryByText('Как проверить охлаждение?')).toBeNull()
  expect(screen.queryByText('Почему упало давление масла?')).toBeNull()
  expect(fetcher).toHaveBeenCalledWith('/api/audit?offset=0&limit=20&vehicle_id=A100AA98&event=agent_turn', expect.anything())
})
