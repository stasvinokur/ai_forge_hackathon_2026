import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { VehicleHistory } from '../domain/vehicle'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { TrendChart } from '../presentation/components/TrendChart'
import { App } from './App'
import { fleetFixture, priorityVehicle } from './fleetFixtures'

function openPage(path = '/fleet') {
  window.history.replaceState(null, '', path)
  const fixture = fleetFixture()
  const fetcher = vi.fn(async (url: RequestInfo | URL) => fixture.response(String(url)))
  render(<App api={createMechanicApi(fetcher)} />)
  return { fixture, fetcher }
}

afterEach(cleanup)

test('сводка показывает счётчики исходного парка и сохраняет приоритет API при фильтрации', async () => {
  const { fetcher } = openPage()

  await screen.findByRole('button', { name: 'Карантин 11' })
  expect(screen.getByRole('button', { name: 'Норма 25' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Требует внимания 14' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'В ремонте 0' })).toBeTruthy()
  const list = within(screen.getByRole('list', { name: 'Приоритетный список' }))
  const links = list.getAllByRole('link')
  expect(links).toHaveLength(50)
  expect(links.slice(0, 2).map((link) => link.textContent)).toEqual(['O263CH47', 'A100AA98'])
  expect(list.getAllByRole('listitem')[0].textContent).toContain(priorityVehicle.reason)
  expect(list.getAllByRole('listitem')[0].textContent).toContain('Повторы кодов · F02')

  fireEvent.change(screen.getByLabelText('Двигатель'), { target: { value: 'ЯМЗ-536' } })

  await screen.findByRole('button', { name: 'Карантин 0' })
  expect(within(screen.getByRole('list', { name: 'Приоритетный список' })).getAllByRole('link')).toHaveLength(39)
  expect(fetcher.mock.calls.some(([url]) =>
    new URL(String(url), window.location.origin).searchParams.get('engine_model') === 'ЯМЗ-536',
  )).toBe(true)
})

test('созданная заявка переводит машину в ремонт и показывает номер TKT в сводке и карточке', async () => {
  const { fixture, fetcher } = openPage()
  await screen.findByRole('button', { name: 'В ремонте 0' })
  fireEvent.click(screen.getByRole('link', { name: 'Журнал агента' }))
  await screen.findByRole('heading', { name: 'Журнал агента' })
  fixture.createTicket()
  fireEvent.click(screen.getByRole('link', { name: 'Сводка парка' }))

  fireEvent.click(await screen.findByRole('button', { name: 'В ремонте 1' }))
  expect(screen.getByRole('button', { name: 'Карантин 10' })).toBeTruthy()
  expect(await screen.findByText('Заявки · TKT-0042')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith('/api/tickets?vehicle_id=O263CH47', expect.anything())
  fireEvent.click(screen.getByRole('link', { name: priorityVehicle.vehicle_id }))
  const tickets = await screen.findByRole('region', { name: 'Заявки в ТОиР' })
  expect(within(tickets).getByText('TKT-0042')).toBeTruthy()
})

test('С4: фильтрует карантин, открывает историю и даёт главному механику перейти в рабочую карточку', async () => {
  openPage()
  fireEvent.click(await screen.findByRole('button', { name: 'Карантин 11' }))
  const links = within(screen.getByRole('list', { name: 'Приоритетный список' })).getAllByRole('link')
  expect(links).toHaveLength(11)
  expect(links[0].textContent).toBe(priorityVehicle.vehicle_id)
  fireEvent.click(links[0])

  const history = await screen.findByRole('table', { name: 'История проверок' })
  expect(within(history).getByText('S-005')).toBeTruthy()
  expect(within(history).getByText('Сбой записи')).toBeTruthy()
  expect(screen.getByRole('figure', { name: 'Динамика показателя отклонения' })).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Журнал по машине' }).getAttribute('href')).toBe('/fleet/audit?vehicle=O263CH47')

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

test('журнал показывает токены, стоимость и задержку и фильтрует ходы по машине', async () => {
  const { fetcher } = openPage('/fleet/audit')

  expect(await screen.findByText('0,00001234 USD')).toBeTruthy()
  expect(screen.getByText('0 USD')).toBeTruthy()
  expect(screen.getAllByText('Вход 120 · выход 35')).toHaveLength(2)
  expect(screen.getAllByText('425 мс')).toHaveLength(2)
  expect(screen.getAllByText('236-3902150-Б РЭ, стр. 248')).toHaveLength(2)
  expect(screen.queryByText('Запись о входе')).toBeNull()

  fireEvent.change(screen.getByLabelText('Машина'), { target: { value: priorityVehicle.vehicle_id } })
  expect(screen.getByText('Почему упало давление масла?')).toBeTruthy()
  expect(screen.queryByText('Как проверить охлаждение?')).toBeNull()
  expect(fetcher).toHaveBeenCalledWith('/api/audit?limit=100', expect.anything())
})
