import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { App } from './App'
import { contractUrl, costsFixture, csv, editableDesignation, marketOffersFixture, offersPath, pricedOffer, pricePath } from './costsFixtures'
import { fleetFixture, priorityVehicle } from './fleetFixtures'

function openCosts(path = '/fleet/costs', getOverview = costsFixture, {
  loadOffers = () => Response.json(marketOffersFixture()),
  acceptOffer = () => Response.json({ price_rub: pricedOffer.price_rub }),
  pricesUnavailableAt,
  needsToirCheck,
}: {
  loadOffers?: () => Response
  acceptOffer?: () => Response | Promise<Response>
  pricesUnavailableAt?: string
  needsToirCheck?: boolean
} = {}) {
  window.history.replaceState(null, '', path)
  const fleet = fleetFixture({ needsToirCheck })
  let price: number | undefined
  let sourceUrl: string | null = null
  const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    if (url === pricesUnavailableAt) return Response.json({ detail: 'Цены ЕИС недоступны' }, { status: 503 })
    switch (url) {
      case '/api/costs': return Response.json(getOverview(price, sourceUrl))
      case '/api/costs/nmck.csv': return new Response(csv, { headers: { 'Content-Type': 'text/csv' } })
      case offersPath: return loadOffers()
      case `${offersPath}/accept`: {
        const result = await acceptOffer()
        if (result.ok) {
          const { url, price_rub } = JSON.parse(String(init?.body))
          price = price_rub
          sourceUrl = url
        }
        return result
      }
      case pricePath: {
        sourceUrl = null
        if (init?.method === 'DELETE') {
          price = undefined
          return new Response(null, { status: 204 })
        }
        price = JSON.parse(String(init?.body)).price_rub
        return Response.json({ price_rub: price })
      }
      default: return fleet.response(String(url))
    }
  })
  render(<App api={createMechanicApi(fetcher)} />)
  return fetcher
}

function ticketParts() {
  return within(screen.getByRole('region', { name: 'Заявки' }))
}

function costsWithDelayEstimate(n: number, failureAvailable = true) {
  const overview = costsFixture()
  const [ticket] = overview.tickets
  const [partContract] = ticket.parts[0].price.contracts
  const contracts = Array.from({ length: n }, (_, index) => {
    const number = String(123 + index)
    return { ...partContract, contract_no: number, eis_url: contractUrl.replace(/123$/, number), unit_price: 764_000 }
  })
  ticket.delay_cost = {
    code: 'F02', failed_node: 'двигатель', basis: 'Низкое давление масла может привести к повреждению двигателя.',
    planned_parts_rub: ticket.parts_rub,
    labor_rate: { median: 1_200, n: 5, p25: 1_000, p75: 1_500 },
    failure: failureAvailable
      ? { median: 764_000, min: 690_000, max: 838_000, n, method: 'медиана цен исполненных контрактов', contracts }
      : null,
    note: 'Наблюдение по ценам госконтрактов, не прогноз',
  }
  return overview
}

async function editablePart() {
  const [designation] = await screen.findAllByText(editableDesignation)
  return within(designation.closest('li')!)
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

test('сводка и затраты показывают признак сверки из своих ответов API', async () => {
  openCosts('/fleet', () => {
    const overview = costsFixture()
    const [ticket] = overview.tickets
    const unknown = { ...ticket, vehicle_id: 'A100AA98', draft_id: 'draft-unknown', state: 'unknown' as const, ticket_id: null }
    return { ...overview, tickets: [unknown, ticket] }
  }, { needsToirCheck: true })

  const card = within((await screen.findByRole('link', { name: priorityVehicle.vehicle_id })).closest('li')!)
  expect(await card.findByText('Требует сверки с ТОиР')).toBeTruthy()
  expect(card.queryByText('Заявок нет')).toBeNull()
  const otherCard = within(screen.getByRole('link', { name: 'A100AA98' }).closest('li')!)
  expect(otherCard.queryByText('Требует сверки с ТОиР')).toBeNull()

  fireEvent.click(screen.getByRole('link', { name: 'Затраты и закупка' }))
  expect(await ticketParts().findByText('Требует сверки с ТОиР')).toBeTruthy()
})

test('вкладка затрат показывает суммы, детали, источники и контракты ЕИС', async () => {
  const fetcher = openCosts('/fleet')
  fireEvent.click(await screen.findByRole('link', { name: 'Затраты и закупка' }))
  expect(await screen.findByRole('heading', { name: 'Затраты и закупка' })).toBeTruthy()
  expect(window.location.pathname).toBe('/fleet/costs')
  expect(screen.getByRole('link', { name: 'Затраты и закупка' }).getAttribute('aria-current')).toBe('page')
  expect(fetcher).toHaveBeenCalledWith('/api/costs', expect.objectContaining({ credentials: 'include' }))
  expect(await screen.findByText('обосновано 5 600 ₽')).toBeTruthy()
  expect(screen.getByText('ориентир 9 400 ₽')).toBeTruthy()
  const parts = ticketParts()
  expect(parts.getByRole('link', { name: priorityVehicle.vehicle_id }).getAttribute('href')).toBe('/fleet/O263CH47')
  for (const label of ['Цена парка', 'ЕИС: 3 контракта, V 15,5 %', 'ЕИС по аналогам',
    'Ориентир ЕИС — не обосновано', 'Нет данных ЕИС']) {
    expect(parts.getByText(label)).toBeTruthy()
  }
  expect(parts.getByText('Найден только один контракт.')).toBeTruthy()
  const summary = parts.getByText('Контракты ЕИС')
  fireEvent.click(summary)
  expect(summary.closest('details')?.open).toBe(true)
  expect(parts.getByText('23.07.2025').getAttribute('datetime')).toBe('2025-07-23')
  expect(parts.getByText('Тульская область')).toBeTruthy()
  const card = parts.getByRole('link', { name: 'Карточка ЕИС' })
  expect(card.getAttribute('href')).toBe(contractUrl)
  expect(card.getAttribute('target')).toBe('_blank')
  expect(card.getAttribute('rel')).toBe('noopener noreferrer')

  const purchase = within(screen.getByRole('table', { name: 'Сводная закупка' }))
  const row = within(purchase.getByText('НМ-01').closest('tr')!)
  expect(row.getByText('Насос масляный')).toBeTruthy()
  expect(row.getByText(priorityVehicle.vehicle_id)).toBeTruthy()
  expect(row.getByText('Ориентир ЕИС — не обосновано')).toBeTruthy()
  expect(screen.getByText('Индекс исполненных контрактов ЕИС')).toBeTruthy()
})

test('карточка затрат сопоставляет плановый ремонт с медианой отказа и показывает малую выборку ЕИС', async () => {
  openCosts('/fleet/costs', () => costsWithDelayEstimate(2))
  const [hero, details] = await screen.findAllByRole('region', { name: 'Цена промедления' })
  expect(within(hero).getByText('Ремонт сейчас — детали ≈ 15 000 ₽ (оценено 4 из 5 позиций)')).toBeTruthy()
  expect(hero.textContent).toContain('Отказ двигателя — около 764\u00a0тыс.\u00a0₽')
  expect(within(hero).getByRole('link', { name: 'Карточка ЕИС' }).getAttribute('href')).toBe(contractUrl)
  const block = within(details)
  for (const text of [
    'Плановый ремонт сейчас', 'детали ≈ 15 000 ₽ (оценено 4 из 5 позиций) + работа по нормам (ставка ≈ 1 200 ₽/ч, медиана ЕИС)',
    'При отказе узла (двигатель)', '≈ 764 000 ₽', 'медиана 2 контрактов, диапазон 690 000–838 000 ₽',
    'мало данных', 'Низкое давление масла может привести к повреждению двигателя.',
    'Наблюдение по ценам госконтрактов, не прогноз',
  ]) {
    expect(block.getByText(text)).toBeTruthy()
  }
  expect(block.getAllByRole('link')).toHaveLength(2)
  expect(block.getByRole('link', { name: 'Контракт ЕИС № 123' }).getAttribute('href')).toBe(contractUrl)
})

test('карточка затрат указывает неизвестную стоимость при отсутствии цен на детали', async () => {
  openCosts('/fleet/costs', () => {
    const overview = costsWithDelayEstimate(2)
    const [ticket] = overview.tickets
    ticket.priced_count = 0
    ticket.parts_rub = 0
    ticket.delay_cost!.planned_parts_rub = 0
    return overview
  })
  const [hero, details] = await screen.findAllByRole('region', { name: 'Цена промедления' })
  expect(within(hero).getByText('Ремонт сейчас — стоимость деталей неизвестна (нет цен ЕИС)')).toBeTruthy()
  const block = within(details)
  expect(block.getByText('стоимость деталей неизвестна (нет цен ЕИС) + работа по нормам (ставка ≈ 1 200 ₽/ч, медиана ЕИС)')).toBeTruthy()
  expect(block.queryByText(/детали ≈ 0/)).toBeNull()
})

test('карточка затрат показывает до трёх карточек из полной выборки ЕИС', async () => {
  openCosts('/fleet/costs', () => costsWithDelayEstimate(4))
  const [, details] = await screen.findAllByRole('region', { name: 'Цена промедления' })
  const block = within(details)
  expect(block.getByText(/медиана 4 контрактов/)).toBeTruthy()
  expect(block.queryByText('мало данных')).toBeNull()
  expect(block.getAllByRole('link').map((link) => link.textContent?.trim())).toEqual([
    'Контракт ЕИС № 123', 'Контракт ЕИС № 124', 'Контракт ЕИС № 125',
  ])
})

test('карточка затрат скрывает блок без оценки отказа', async () => {
  openCosts('/fleet/costs', () => {
    const overview = costsWithDelayEstimate(2, false)
    const [ticket] = overview.tickets
    return { ...overview, tickets: [
      ticket,
      { ...ticket, draft_id: 'draft-9', delay_cost: null },
    ] }
  })
  const tickets = within(await screen.findByRole('region', { name: 'Заявки' }))
  expect(tickets.getAllByRole('article')).toHaveLength(2)
  expect(tickets.queryByRole('region', { name: 'Цена промедления' })).toBeNull()
  expect(screen.queryByRole('region', { name: 'Цена промедления' })).toBeNull()
})

test('своя цена проверяет ввод, сохраняет PUT и сбрасывается DELETE с перезагрузкой затрат', async () => {
  const fetcher = openCosts()
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Своя цена' }))
  fireEvent.change(row.getByLabelText('Цена, ₽'), { target: { value: '0' } })
  fireEvent.click(row.getByRole('button', { name: 'Сохранить' }))
  expect(row.getByRole('alert').textContent).toBe('Введите цену больше нуля.')
  expect(fetcher.mock.calls.some(([url]) => url === pricePath)).toBe(false)

  fireEvent.change(row.getByLabelText('Цена, ₽'), { target: { value: '950,50' } })
  fireEvent.change(row.getByLabelText('Поставщик (необязательно)'), { target: { value: '  Поставщик парка  ' } })
  fireEvent.click(row.getByRole('button', { name: 'Сохранить' }))
  expect(await row.findByText('Цена парка')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith(pricePath, expect.objectContaining({
    method: 'PUT', credentials: 'include',
    body: JSON.stringify({ price_rub: 950.5, supplier: 'Поставщик парка', source: 'fleet' }),
  }))
  fireEvent.click(await row.findByRole('button', { name: 'Своя цена' }))
  fireEvent.click(row.getByRole('button', { name: 'Сбросить' }))
  expect(await row.findByText('Нет данных ЕИС')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith(pricePath, expect.objectContaining({ method: 'DELETE', credentials: 'include' }))
  expect(fetcher.mock.calls.filter(([url]) => url === '/api/costs')).toHaveLength(3)
})

test('поиск раскрывает до пяти предложений с ценой, сравнением, временем и ссылками продавцов', async () => {
  const data = marketOffersFixture()
  const extras = Array.from({ length: 4 }, (_, index) => ({
    ...data.offers[1], url: `https://order.example/items/${index}`, title: `Деталь № ${index + 3}`,
  }))
  const fetcher = openCosts(undefined, undefined, { loadOffers: () => Response.json({ ...data, offers: [...data.offers, ...extras] }) })
  const row = await editablePart()
  const search = row.getByRole('button', { name: 'Найти предложения' })
  expect(search.getAttribute('aria-expanded')).toBe('false')
  expect(fetcher.mock.calls.some(([url]) => url === offersPath)).toBe(false)
  fireEvent.click(search)
  expect(search.getAttribute('aria-expanded')).toBe('true')
  const title = await row.findByText(pricedOffer.title)
  expect(title.querySelector('b')).toBeNull()
  const offer = within(title.closest('li')!)
  expect(offer.getByText(pricedOffer.domain)).toBeTruthy()
  expect(offer.getByText('1 199,5 ₽')).toBeTruthy()
  expect(offer.getByText('на 20,03 % ниже обоснованной цены ЕИС (1 500 ₽)')).toBeTruthy()
  expect(offer.getByText(pricedOffer.snippet)).toBeTruthy()
  const link = offer.getByRole('link', { name: 'Открыть у продавца' })
  expect(link.getAttribute('href')).toBe(pricedOffer.url)
  expect(link.getAttribute('target')).toBe('_blank')
  expect(link.getAttribute('rel')).toBe('noopener noreferrer nofollow')
  expect(row.getAllByRole('link', { name: 'Открыть у продавца' })).toHaveLength(5)
  expect(row.queryByText('Деталь № 6')).toBeNull()
  const unpriced = within(row.getByText('Деталь под заказ').closest('li')!)
  expect(unpriced.getByText('цена не указана')).toBeTruthy()
  expect(unpriced.queryByRole('button', { name: 'Принять как цену парка' })).toBeNull()
  expect(row.getByText('Найдено в интернете, не проверено. Цены и наличие уточняйте у продавца')).toBeTruthy()
  expect(row.getByText(/^Обновлено \d{2}:\d{2}$/).getAttribute('datetime')).toBe(data.cached_at)
  expect(fetcher).toHaveBeenCalledWith(offersPath, { credentials: 'include', signal: expect.any(AbortSignal) })
  fireEvent.click(search)
  expect(search.getAttribute('aria-expanded')).toBe('false')
  expect(row.queryByRole('link', { name: 'Открыть у продавца' })).toBeNull()
})

test('при notice сохраняет справочную оценку ЕИС и позволяет повторить поиск', async () => {
  const loadOffers = vi.fn()
    .mockImplementationOnce(() => Response.json({
      ...marketOffersFixture(), offers: [], cached_at: null, notice: 'service_unavailable',
      eis: { basis: 'reference', unit_price: 940.5, n: 1, v_percent: null },
    }))
    .mockImplementationOnce(() => Response.json(marketOffersFixture()))
  openCosts(undefined, undefined, { loadOffers })
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Найти предложения' }))
  expect(await row.findByText('Поиск предложений сейчас недоступен')).toBeTruthy()
  expect(row.getByText('ориентир ЕИС 940,5 ₽ (не обосновано)')).toBeTruthy()
  expect(row.queryByText(/Обновлено/)).toBeNull()
  expect(row.queryByText(/% (ниже|выше)/)).toBeNull()
  fireEvent.click(row.getByRole('button', { name: 'Повторить поиск' }))
  expect(await row.findByText(pricedOffer.title)).toBeTruthy()
  expect(loadOffers).toHaveBeenCalledTimes(2)
})

test('принятие цены выполняет POST, затем обновляет затраты и ссылки на поставщика', async () => {
  let resolveAccept!: (response: Response) => void
  const saving = new Promise<Response>((resolve) => { resolveAccept = resolve })
  const fetcher = openCosts(undefined, undefined, { acceptOffer: () => saving })
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Найти предложения' }))
  const accept = await row.findByRole<HTMLButtonElement>('button', { name: 'Принять как цену парка' })
  await waitFor(() => expect(accept.disabled).toBe(false))
  fireEvent.click(accept)
  expect(await row.findByText('Сохраняем цену парка…')).toBeTruthy()
  expect(accept.disabled).toBe(true)
  expect(fetcher.mock.calls.filter(([url]) => url === '/api/costs')).toHaveLength(1)
  resolveAccept(Response.json({ price_rub: pricedOffer.price_rub }))
  const source = await row.findByRole('link', { name: 'Цена поставщика (интернет)' })
  expect(source.getAttribute('href')).toBe(pricedOffer.url)
  expect(source.getAttribute('target')).toBe('_blank')
  expect(source.getAttribute('rel')).toBe('noopener noreferrer nofollow')
  expect(await row.findByText('Цена парка сохранена.')).toBeTruthy()
  const purchase = within(screen.getByRole('table', { name: 'Сводная закупка' }))
  expect(purchase.getByRole('link', { name: 'Цена поставщика (интернет)' }).getAttribute('href')).toBe(pricedOffer.url)
  expect(purchase.getByText('1 199,5 ₽')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith(`${offersPath}/accept`, expect.objectContaining({
    method: 'POST', credentials: 'include', body: JSON.stringify({ url: pricedOffer.url, price_rub: pricedOffer.price_rub }),
  }))
  expect(fetcher.mock.calls.map(([url]) => url).filter((url) => url === '/api/costs' || url === `${offersPath}/accept`))
    .toEqual(['/api/costs', `${offersPath}/accept`, '/api/costs'])
})

test('при 409 показывает новую цену и сохраняет её после повторного подтверждения', async () => {
  const acceptOffer = vi.fn()
    .mockImplementationOnce(() => Response.json({ detail: 'Цена изменилась', current_price_rub: 1300 }, { status: 409 }))
    .mockImplementationOnce(() => Response.json({ price_rub: 1300 }))
  const fetcher = openCosts(undefined, undefined, { acceptOffer })
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Найти предложения' }))
  fireEvent.click(await row.findByRole('button', { name: 'Принять как цену парка' }))
  expect(await row.findByText('Цена у продавца изменилась: было 1 199,5 ₽, сейчас 1 300 ₽')).toBeTruthy()
  expect(acceptOffer).toHaveBeenCalledTimes(1)
  expect(fetcher.mock.calls.filter(([url]) => url === '/api/costs')).toHaveLength(1)

  fireEvent.click(row.getByRole('button', { name: /^Принять 1\s300\s₽$/ }))
  expect(await row.findByText('Цена парка сохранена.')).toBeTruthy()
  expect(row.queryByRole('alert')).toBeNull()
  const purchase = within(screen.getByRole('table', { name: 'Сводная закупка' }))
  expect(purchase.getAllByText('1 300 ₽')).toHaveLength(2)
  const acceptBodies = fetcher.mock.calls.filter(([url]) => url === `${offersPath}/accept`)
    .map(([, init]) => JSON.parse(String(init?.body)))
  expect(acceptBodies).toEqual([
    { url: pricedOffer.url, price_rub: pricedOffer.price_rub },
    { url: pricedOffer.url, price_rub: 1300 },
  ])
})

test('отмена подтверждения новой цены не сохраняет предложение', async () => {
  const acceptOffer = vi.fn(() => Response.json({ detail: 'Цена изменилась', current_price_rub: 1300 }, { status: 409 }))
  const fetcher = openCosts(undefined, undefined, { acceptOffer })
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Найти предложения' }))
  const accept = await row.findByRole<HTMLButtonElement>('button', { name: 'Принять как цену парка' })
  fireEvent.click(accept)
  fireEvent.click(await row.findByRole('button', { name: 'Отмена' }))

  await waitFor(() => expect(row.queryByRole('alert')).toBeNull())
  expect(row.queryByRole('button', { name: /^Принять 1\s300\s₽$/ })).toBeNull()
  expect(accept.disabled).toBe(false)
  expect(acceptOffer).toHaveBeenCalledTimes(1)
  expect(fetcher.mock.calls.filter(([url]) => url === '/api/costs')).toHaveLength(1)
})

test('при 409 без текущей цены повторяет поиск устаревшего предложения', async () => {
  const loadOffers = vi.fn()
    .mockImplementationOnce(() => Response.json(marketOffersFixture()))
    .mockImplementationOnce(() => Response.json({ ...marketOffersFixture(), offers: [] }))
  const acceptOffer = vi.fn(() => Response.json({ detail: 'Предложение недоступно', current_price_rub: null }, { status: 409 }))
  openCosts(undefined, undefined, { loadOffers, acceptOffer })
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Найти предложения' }))
  const accept = await row.findByRole<HTMLButtonElement>('button', { name: 'Принять как цену парка' })
  fireEvent.click(accept)

  expect((await row.findByRole('alert')).textContent).toBe('Предложение устарело, обновите поиск')
  expect(accept.disabled).toBe(true)
  expect(row.queryByRole('button', { name: /^Принять \d/ })).toBeNull()
  fireEvent.click(row.getByRole('button', { name: 'Повторить поиск' }))
  expect(await row.findByText('Предложений не найдено.')).toBeTruthy()
  expect(row.queryByRole('alert')).toBeNull()
  expect(loadOffers).toHaveBeenCalledTimes(2)
  expect(acceptOffer).toHaveBeenCalledTimes(1)
})

test('показывает понятную ошибку 422 при поиске и сохранении предложения', async () => {
  const loadOffers = vi.fn()
    .mockImplementationOnce(() => Response.json({}, { status: 422 }))
    .mockImplementationOnce(() => Response.json(marketOffersFixture()))
  const fetcher = openCosts(undefined, undefined, { loadOffers, acceptOffer: () => Response.json({}, { status: 422 }) })
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Найти предложения' }))
  expect((await row.findByRole('alert')).textContent).toBe('Обозначение не найдено в руководствах.')
  fireEvent.click(row.getByRole('button', { name: 'Повторить поиск' }))
  const accept = await row.findByRole<HTMLButtonElement>('button', { name: 'Принять как цену парка' })
  await waitFor(() => expect(accept.disabled).toBe(false))
  fireEvent.click(accept)
  expect((await row.findByRole('alert')).textContent).toBe('Предложение больше недоступно для сохранения. Повторите поиск.')
  expect(fetcher.mock.calls.filter(([url]) => url === '/api/costs')).toHaveLength(1)
  expect(fetcher.mock.calls.filter(([url]) => url === `${offersPath}/accept`)).toHaveLength(1)
})

test('сообщает о недоступности цен ЕИС при загрузке затрат', async () => {
  openCosts(undefined, undefined, { pricesUnavailableAt: '/api/costs' })
  expect((await screen.findByRole('alert')).textContent).toBe('Цены ЕИС недоступны')
  expect(screen.getByRole('button', { name: 'Повторить' })).toBeTruthy()
})

test('сообщает о недоступности цен ЕИС при выгрузке CSV', async () => {
  openCosts(undefined, undefined, { pricesUnavailableAt: '/api/costs/nmck.csv' })
  fireEvent.click(await screen.findByRole('button', { name: 'Обоснование НМЦК (CSV)' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Цены ЕИС недоступны')
})

test.each([offersPath, `${offersPath}/accept`])('сообщает о недоступности цен ЕИС для %s', async (pricesUnavailableAt) => {
  openCosts(undefined, undefined, { pricesUnavailableAt })
  const row = await editablePart()
  fireEvent.click(row.getByRole('button', { name: 'Найти предложения' }))
  if (pricesUnavailableAt !== offersPath) {
    fireEvent.click(await row.findByRole('button', { name: 'Принять как цену парка' }))
  }
  expect((await row.findByRole('alert')).textContent).toBe('Цены ЕИС недоступны')
})

test('скачивание НМЦК получает CSV с cookie и сохраняет его как nmck.csv', async () => {
  const createObjectURL = vi.fn(() => 'blob:mock-csv')
  const revokeObjectURL = vi.fn()
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = createObjectURL
    static revokeObjectURL = revokeObjectURL
  })
  let filename: string | undefined
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    filename = this.download
  })
  const fetcher = openCosts()
  fireEvent.click(await screen.findByRole('button', { name: 'Обоснование НМЦК (CSV)' }))
  await waitFor(() => expect(download).toHaveBeenCalledOnce())
  expect(fetcher).toHaveBeenCalledWith('/api/costs/nmck.csv', { credentials: 'include' })
  expect(createObjectURL).toHaveBeenCalledWith(expect.any(Blob))
  expect(filename).toBe('nmck.csv')
})

test('приоритетный список суммирует несколько заявок машины и помечает ориентиры', async () => {
  openCosts('/fleet', () => {
    const overview = costsFixture()
    const [ticket] = overview.tickets
    return { ...overview, tickets: [
      ticket,
      { ...ticket, draft_id: 'draft-9', parts_rub: 400, reference_rub: 0 },
      { ...ticket, draft_id: 'draft-10', vehicle_id: 'A100AA98', priced_count: 0, parts_rub: 0, reference_rub: 0 },
    ] }
  })
  const chip = await screen.findByText('≈ 15 400 ₽ детали')
  expect(within(chip.closest('li')!).getByRole('link', { name: priorityVehicle.vehicle_id })).toBeTruthy()
  expect(chip.parentElement?.textContent).toContain('~')
  const delayChip = screen.getByText('отказ: двигатель ≈ 764 тыс. ₽')
  expect(delayChip.parentElement).toBe(chip.parentElement?.parentElement)
  expect(screen.getAllByText(/≈ .* ₽ детали/)).toHaveLength(1)
})
