import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ApiError } from '../application/ports'
import type { MechanicApi } from '../application/ports'
import type { AgentAnswer, AgentEvent, Verdict } from '../domain/agent'
import type { TicketConfirmation, TicketDraft, TicketSummary } from '../domain/ticket'
import type { VehicleCheck, VehicleDetail } from '../domain/vehicle'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { App } from './App'

// jsdom не реализует открытие HTML-диалога в верхнем слое.
if (!HTMLDialogElement.prototype.showModal) {
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { value(this: HTMLDialogElement) { this.open = true } },
    close: { value(this: HTMLDialogElement) { this.open = false } },
  })
}

const latest: VehicleCheck = {
  session_id: 'S-0043',
  checked_at: '2026-11-15T15:10:00+03:00',
  status: 'anomaly',
  anomaly_type: 'F02',
  anomaly_title: 'Низкое давление масла',
  anomaly_score: 0.85,
  confidence: 0.91,
  signal_quality: 'good',
}

const vehicle: VehicleDetail = {
  vehicle_id: 'T792HO98',
  garage_no: 'Г-112',
  make: 'Урал',
  model: 'Урал-5557-10',
  vehicle_type: 'грузовой автомобиль',
  engine_model: 'ЯМЗ-236М2',
  fuel: 'дизель',
  last_session_id: latest.session_id,
  last_checked_at: latest.checked_at,
  last_status: latest.status,
  triage: 'quarantine',
  sessions: [latest, {
    ...latest,
    session_id: 'S-0042',
    checked_at: '2026-10-31T10:10:00+03:00',
    status: 'normal',
    anomaly_type: null,
    anomaly_title: null,
  }],
}

const verdict: Verdict = {
  vehicle_id: vehicle.vehicle_id,
  session_id: latest.session_id,
  status: latest.status,
  anomaly_type: latest.anomaly_type,
  anomaly_title: latest.anomaly_title,
  anomaly_score: latest.anomaly_score,
  confidence: latest.confidence,
  signal_quality: latest.signal_quality,
  color: 'red',
  reasons: ['Осмотрите узел.'],
  references: [],
  inspection_confirmed: false,
}

const diagnosisLabel = 'Получить результат диагностики'
const ticketLabel = 'Создать заявку'
const inspectionLabel = 'Осмотр подтвердил дефект'
const done: AgentEvent = { event: 'done', data: { rounds: 1, usage: { prompt: 0, completion: 0, cached_tokens: 0, cost: null } } }
const citation = { designation: '236.01.01 РК', pdf_page: 286, doc_id: 'yamz236_rk', chunk_id: '1' }
const citationLabel = '236.01.01 РК, стр. 286'
const directAnswer: AgentAnswer = {
  kind: 'direct',
  sections: { answer: 'Найдите раздел «Проверка давления масла».' },
  citations: [citation],
  refusal_reason: null,
}

function chatEvents(...events: AgentEvent[]): MechanicApi['chat'] {
  return vi.fn(async function* () {
    yield* events
    yield done
  })
}

function openPage(overrides: Partial<MechanicApi> = {}, path = '/mechanic/T792HO98') {
  window.history.replaceState(null, '', path)
  const api: MechanicApi = {
    getSession: vi.fn().mockResolvedValue({ login: 'mechanic', role: 'mechanic', consentGranted: true }),
    login: vi.fn(),
    acceptConsent: vi.fn(),
    logout: vi.fn(),
    listVehicles: vi.fn().mockResolvedValue([
      vehicle, { ...vehicle, vehicle_id: 'H142OX78', garage_no: 'Г-113', triage: 'attention' },
    ]),
    getVehicle: vi.fn().mockResolvedValue(vehicle),
    getChatMessages: vi.fn().mockResolvedValue([]),
    getPdfPage: vi.fn(),
    confirmInspection: vi.fn().mockResolvedValue({ inspection_confirmed: true }),
    listTickets: vi.fn().mockResolvedValue([]),
    updateTicketDraft: vi.fn(),
    confirmTicketDraft: vi.fn(),
    chat: chatEvents(),
    ...overrides,
  }
  render(<App api={api} />)
  return api
}

async function diagnose() {
  const button = await screen.findByRole<HTMLButtonElement>('button', { name: diagnosisLabel })
  await waitFor(() => expect(button.disabled).toBe(false))
  fireEvent.click(button)
}

async function ask(question: string) {
  fireEvent.change(await screen.findByRole('textbox', { name: 'Вопрос агенту' }), { target: { value: question } })
  const send = screen.getByRole<HTMLButtonElement>('button', { name: 'Отправить' })
  await waitFor(() => expect(send.disabled).toBe(false))
  fireEvent.click(send)
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('находит машину по госномеру и гаражному номеру, открывает последнюю проверку', async () => {
  const api = openPage({}, '/mechanic')
  await screen.findByRole('link', { name: /H142OX78/ })
  const search = screen.getByRole('searchbox', { name: 'Госномер или гаражный номер' })

  for (const query of ['г 112', 'Т792', 'T792']) {
    fireEvent.change(search, { target: { value: query } })
    expect(screen.queryByRole('link', { name: /H142OX78/ })).toBeNull()
    expect(screen.getByRole('link', { name: /T792HO98.*ЯМЗ-236М2.*Карантин/ })).toBeTruthy()
  }

  fireEvent.click(screen.getByRole('link', { name: /T792HO98/ }))
  const checks = await screen.findByRole<HTMLSelectElement>('combobox', { name: 'Проверка' })
  expect(checks.value).toBe('S-0043')
  expect(Array.from(checks.options, (option) => option.value)).toEqual(['S-0043', 'S-0042'])
  expect(api.getVehicle).toHaveBeenCalledWith('T792HO98', expect.any(AbortSignal))

  fireEvent.change(checks, { target: { value: 'S-0042' } })
  await diagnose()
  expect(api.chat).toHaveBeenCalledExactlyOnceWith({
    vehicle_id: 'T792HO98', session_id: 'S-0042', message: diagnosisLabel, draft_requested: false,
  }, expect.any(AbortSignal))
})

test.each([
  ['green', 'normal', 'Норма — можно эксплуатировать', false],
  ['yellow_preliminary', 'anomaly', 'Предварительно: модель не уверена', false],
  ['red', 'anomaly', 'Отклонение: Низкое давление масла', true],
  ['grey', 'check_failed', 'Сбой записи — повторите запись', false],
] as const)('показывает вердикт %s и применяет правило заявки', async (color, status, title, canRequest) => {
  openPage({
    chat: chatEvents({
      event: 'verdict',
      data: { ...verdict, color, status, signal_quality: color === 'yellow_preliminary' ? 'warning' : 'good' },
    }),
  })
  await diagnose()

  expect(await screen.findByRole('heading', { name: title })).toBeTruthy()
  expect(screen.getByText('Осмотрите узел.')).toBeTruthy()
  expect(Boolean(screen.queryByRole('button', { name: ticketLabel }))).toBe(canRequest)
  if (color === 'red') expect(screen.getByText(/Риск при эксплуатации/)).toBeTruthy()
  if (color === 'yellow_preliminary') {
    expect(screen.getByText(/Уверенность: 91\s*%/)).toBeTruthy()
    expect(screen.getByText('В записи есть помехи')).toBeTruthy()
  } else {
    expect(screen.queryByRole('button', { name: inspectionLabel })).toBeNull()
  }
})

test('показывает предупреждение об инъекции, несовместимый код и источники у каждого шага', async () => {
  openPage({
    chat: chatEvents(
      { event: 'verdict', data: { ...verdict, color: 'yellow_preliminary', reasons: ['Код требует проверки.'] } },
      { event: 'injection_warning', data: { message: 'Посторонняя команда проигнорирована.' } },
      { event: 'answer', data: {
        kind: 'diagnostic',
        sections: { checks: '1. Проверьте давление.\n2. Осмотрите фильтр.', repair: '- Замените фильтр.' },
        citations: [citation],
        refusal_reason: null,
      } },
    ),
  })
  await diagnose()

  expect((await screen.findByRole('alert')).textContent).toContain('В ответе ML обнаружен посторонний текст-команда')
  expect(screen.getByText('Код не соответствует конструкции двигателя')).toBeTruthy()
  expect(screen.getByText('Проверьте давление.')).toBeTruthy()
  expect(screen.getByText('Осмотрите фильтр.')).toBeTruthy()
  expect(screen.getByText('Замените фильтр.')).toBeTruthy()
  for (const heading of ['Проверки', 'Ремонт']) {
    const section = screen.getByRole('heading', { name: heading }).parentElement!
    const steps = within(section).getAllByRole('listitem')
    for (const step of steps) expect(within(step).getByRole('button', { name: citationLabel })).toBeTruthy()
  }
})

test('открывает создание черновика только после успешного подтверждения осмотра', async () => {
  let confirm!: (result: { inspection_confirmed: true }) => void
  const waitingForConfirmation = new Promise<{ inspection_confirmed: true }>((resolve) => {
    confirm = resolve
  })
  const api = openPage({
    chat: chatEvents({ event: 'verdict', data: { ...verdict, color: 'yellow_preliminary' } }),
    confirmInspection: vi.fn()
      .mockRejectedValueOnce(new ApiError(503, 'Сервис недоступен.'))
      .mockReturnValueOnce(waitingForConfirmation),
  })
  await diagnose()

  expect(screen.queryByRole('button', { name: ticketLabel })).toBeNull()
  fireEvent.click(await screen.findByRole('button', { name: inspectionLabel }))
  expect((await screen.findByRole('alert')).textContent).toBe('Сервис недоступен.')
  expect(screen.queryByRole('button', { name: ticketLabel })).toBeNull()

  fireEvent.click(screen.getByRole('button', { name: inspectionLabel }))
  expect(api.confirmInspection).toHaveBeenLastCalledWith({
    vehicle_id: 'T792HO98', session_id: 'S-0043',
  }, expect.any(AbortSignal))
  expect(screen.queryByRole('button', { name: ticketLabel })).toBeNull()
  confirm({ inspection_confirmed: true })

  fireEvent.click(await screen.findByRole('button', { name: ticketLabel }))
  expect(api.chat).toHaveBeenLastCalledWith({
    vehicle_id: 'T792HO98', session_id: 'S-0043', message: ticketLabel, draft_requested: true,
  }, expect.any(AbortSignal))
})

test('показывает статус инструмента, отправляет быстрый вопрос и отменяет поток при смене проверки', async () => {
  let finish!: () => void
  const wait = new Promise<void>((resolve) => { finish = resolve })
  const api = openPage({
    chat: vi.fn(async function* (): AsyncGenerator<AgentEvent> {
      yield { event: 'tool_started', data: { tool: 'search_manual' } }
      await wait
      yield { event: 'verdict', data: verdict }
      yield done
    }),
  })
  const quickQuestion = await screen.findByRole<HTMLButtonElement>('button', { name: 'Момент затяжки' })
  await waitFor(() => expect(quickQuestion.disabled).toBe(false))
  fireEvent.click(quickQuestion)
  expect(await screen.findByText('Ищу в руководстве…')).toBeTruthy()
  expect(api.chat).toHaveBeenCalledWith({
    vehicle_id: 'T792HO98', session_id: 'S-0043', message: 'Момент затяжки', draft_requested: false,
  }, expect.any(AbortSignal))

  const signal = vi.mocked(api.chat).mock.calls[0][1]
  fireEvent.change(screen.getByRole('combobox', { name: 'Проверка' }), { target: { value: 'S-0042' } })
  expect(signal?.aborted).toBe(true)
  finish()
  expect(screen.queryByText('Ищу в руководстве…')).toBeNull()
  expect(screen.queryByRole('heading', { name: /Отклонение:/ })).toBeNull()
})

test('собирает SSE с дельтами, секциями и цитатами в один ответ агента', async () => {
  let stream!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({ start(controller) { stream = controller } })
  const fetcher = vi.fn().mockResolvedValue(new Response(body, { headers: { 'Content-Type': 'text/event-stream' } }))
  const api = openPage({ chat: createMechanicApi(fetcher).chat })
  const emit = ({ event, data }: AgentEvent) => {
    stream.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`))
  }

  await ask('  Какие проверки нужны?  ')
  expect(within(screen.getByRole('article', { name: 'Механик' })).getByText('Какие проверки нужны?')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith('/api/chat', expect.objectContaining({
    body: JSON.stringify({ vehicle_id: vehicle.vehicle_id, session_id: latest.session_id, message: 'Какие проверки нужны?', draft_requested: false }),
  }))
  emit({ event: 'tool_started', data: { tool: 'search_manual' } })
  expect(await screen.findByText('Ищу в руководстве…')).toBeTruthy()
  emit({ event: 'delta', data: { text: 'Смотрю ' } })
  emit({ event: 'delta', data: { text: 'результат.' } })
  expect(await screen.findByText('Смотрю результат.')).toBeTruthy()
  emit({
    event: 'answer',
    data: {
      kind: 'diagnostic', refusal_reason: null, citations: [citation, { ...citation, chunk_id: '2' }],
      sections: {
        observations: 'Есть отклонение.',
        hypotheses: 'Фильтр может быть засорён.',
        checks: '1. Проверьте давление.\n2. Осмотрите фильтр.',
        repair: 'Замените фильтр после осмотра.',
        limitations: 'Требуется осмотр.',
      },
    },
  })
  emit(done)

  await screen.findByRole('heading', { name: 'Ограничения' })
  const answer = screen.getByRole('article', { name: 'Агент' })
  expect(within(answer).getAllByRole('heading').map((heading) => heading.textContent)).toEqual([
    'Наблюдения', 'Гипотезы', 'Проверки', 'Ремонт', 'Источники', 'Ограничения',
  ])
  expect(Array.from(answer.querySelectorAll('ol li p'), (step) => step.textContent)).toEqual([
    'Проверьте давление.', 'Осмотрите фильтр.', 'Замените фильтр после осмотра.',
  ])
  expect(within(within(answer).getByRole('list', { name: 'Источники ответа' })).getAllByRole('button')).toHaveLength(1)
  expect(screen.queryByText('Смотрю результат.')).toBeNull()
  expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Вопрос агенту' }).value).toBe('')
  expect(api.getChatMessages).toHaveBeenCalledTimes(1)
})

test('при открытии показывает сохранённые ответы выбранной проверки машины', async () => {
  const fetcher = vi.fn(async (path: RequestInfo | URL) => Response.json(String(path).includes('S-0043') ? [
    { role: 'user', text: 'Где найти проверку?', created_at: latest.checked_at },
    { role: 'agent', text: directAnswer.sections.answer, answer: directAnswer, created_at: latest.checked_at },
  ] : []))
  openPage({ getChatMessages: createMechanicApi(fetcher).getChatMessages })
  expect(await screen.findByText('Где найти проверку?')).toBeTruthy()
  expect(screen.getByRole('button', { name: citationLabel })).toBeTruthy()
  expect(screen.queryByRole('heading', { name: 'Наблюдения' })).toBeNull()
  expect(fetcher).toHaveBeenCalledWith('/api/chat/T792HO98/messages?session_id=S-0043', expect.objectContaining({
    credentials: 'include', signal: expect.any(AbortSignal),
  }))

  fireEvent.change(screen.getByRole('combobox', { name: 'Проверка' }), { target: { value: 'S-0042' } })
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith('/api/chat/T792HO98/messages?session_id=S-0042', expect.anything()))
  expect(screen.queryByText('Где найти проверку?')).toBeNull()
})

test('чип открывает PNG с фрагментом для подсветки и кнопками масштаба', async () => {
  const imageUrl = 'blob:page-286'
  const revoke = vi.fn()
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => imageUrl)
    static revokeObjectURL = revoke
  })
  const fetcher = vi.fn().mockResolvedValue(new Response('png', { headers: { 'Content-Type': 'image/png' } }))
  openPage({ chat: chatEvents({ event: 'answer', data: directAnswer }), getPdfPage: createMechanicApi(fetcher).getPdfPage })
  await diagnose()
  fireEvent.click(await screen.findByRole('button', { name: citationLabel }))
  const dialog = await screen.findByRole('dialog', { name: citationLabel })
  const image = await within(dialog).findByRole('img', { name: `Страница руководства ${citationLabel}` })
  expect(image.getAttribute('src')).toBe(imageUrl)
  const [requestedUrl, options] = fetcher.mock.calls[0]
  const requested = new URL(requestedUrl, 'http://localhost')
  expect(requested.pathname).toBe('/api/pages/yamz236_rk/286.png')
  expect(requested.searchParams.get('highlight')).toBe('Проверка давления масла')
  expect(options).toEqual(expect.objectContaining({ credentials: 'include', signal: expect.any(AbortSignal) }))

  fireEvent.click(within(dialog).getByRole('button', { name: 'Увеличить масштаб' }))
  expect(image.style.width).toBe('125%')
  fireEvent.click(within(dialog).getByRole('button', { name: 'Закрыть' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(revoke).toHaveBeenCalledWith(imageUrl)
})

test('404 страницы PDF оставляет диалог открытым с понятной плашкой', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({ detail: 'PDF не загружен. Выполните make manuals.' }, { status: 404 }))
  openPage({ chat: chatEvents({ event: 'answer', data: directAnswer }), getPdfPage: createMechanicApi(fetcher).getPdfPage })
  await diagnose()
  fireEvent.click(await screen.findByRole('button', { name: citationLabel }))
  const dialog = await screen.findByRole('dialog', { name: citationLabel })
  expect((await within(dialog).findByRole('alert')).textContent).toBe('PDF не загружен.')
})

test('показывает отказ по руководству с моделью двигателя', async () => {
  openPage({ chat: chatEvents({ event: 'answer', data: { ...directAnswer, citations: [], sections: {}, refusal_reason: 'low_relevance' } }) })
  await ask('Есть ли такая операция в руководстве?')
  const banner = await within(screen.getByRole('article', { name: 'Агент' })).findByText(
    'В руководстве на ЯМЗ-236М2 не нашлось ответа. Рекомендую осмотр и дефектовку узла.',
  )
  expect(banner.getAttribute('role')).toBe('status')
  expect(screen.queryByText('low_relevance')).toBeNull()
})

test('ошибка SSE остаётся в ленте после следующего успешного вопроса', async () => {
  openPage({
    chat: vi.fn()
      .mockImplementationOnce(chatEvents({ event: 'error', data: { message: 'Сервис руководств недоступен.' } }))
      .mockImplementationOnce(chatEvents({ event: 'answer', data: directAnswer })),
  })
  await ask('Найдите руководство')
  const chat = screen.getByRole('region', { name: 'Чат с агентом' })
  expect((await within(chat).findByRole('alert')).textContent).toBe('Сервис руководств недоступен.')
  await ask('Найдите страницу')
  expect(await within(chat).findByText(directAnswer.sections.answer!)).toBeTruthy()
  expect(within(chat).getByRole('alert').textContent).toBe('Сервис руководств недоступен.')
  expect(within(chat).getByText('Найдите руководство')).toBeTruthy()
})

const draft: TicketDraft = {
  draft_id: 'draft-1',
  revision: 1,
  state: 'draft',
  recommended_urgency: 'high',
  urgency: 'high',
  urgency_reason: 'Низкое давление масла может повредить двигатель.',
  payload: {
    vehicle_id: vehicle.vehicle_id,
    session_id: latest.session_id,
    anomaly_type: 'F02',
    conclusion: 'Выявлено низкое давление масла.',
    urgency: 'high',
    operations: ['Проверьте давление.', 'Осмотрите фильтр.'],
    spare_parts: ['236-1012005'],
    references: [{ manual: citation.designation, pdf_page: citation.pdf_page }],
  },
}

const created: TicketConfirmation = {
  draft_id: draft.draft_id, revision: 1, state: 'created', ticket_id: 'TKT-0001', message: null,
}
const storedTicket: TicketSummary = {
  draft_id: draft.draft_id, ticket_id: 'TKT-0001', session_id: latest.session_id, anomaly_type: 'F02',
  urgency: 'high', state: 'created', created_by: 'mechanic', created_at: latest.checked_at,
}
const confirmLabel = 'Подтвердить и отправить в ТОиР'

async function reviewTicket(overrides: Partial<MechanicApi> = {}, ticket = draft) {
  const api = openPage({
    chat: vi.fn(async function* (request: Parameters<MechanicApi['chat']>[0]): AsyncGenerator<AgentEvent> {
      if (request.draft_requested) yield { event: 'ticket_draft', data: ticket }
      else yield { event: 'verdict', data: verdict }
      yield done
    }),
    ...overrides,
  })
  await diagnose()
  const request = await screen.findByRole<HTMLButtonElement>('button', { name: ticketLabel })
  await waitFor(() => expect(request.disabled).toBe(false))
  fireEvent.click(request)
  return { api, card: await screen.findByRole('region', { name: 'Карточка заявки' }) }
}

test('показывает черновик в чате и открывает указанную в нём страницу руководства', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({ detail: 'PDF не загружен.' }, { status: 404 }))
  const { api, card } = await reviewTicket({ getPdfPage: createMechanicApi(fetcher).getPdfPage })

  expect(api.chat).toHaveBeenLastCalledWith({
    vehicle_id: vehicle.vehicle_id, session_id: latest.session_id, message: ticketLabel, draft_requested: true,
  }, expect.any(AbortSignal))
  for (const text of [vehicle.vehicle_id, latest.session_id, 'F02 · Низкое давление масла', draft.payload.conclusion, '236-1012005']) {
    expect(within(card).getByText(text)).toBeTruthy()
  }
  expect(within(card).getByText(/Низкое давление масла может повредить двигатель/)).toBeTruthy()
  expect(Array.from(card.querySelectorAll('ol li'), (item) => item.textContent)).toEqual(draft.payload.operations)

  fireEvent.click(within(card).getByRole('button', { name: citationLabel }))
  const dialog = await screen.findByRole('dialog', { name: citationLabel })
  await within(dialog).findByRole('alert')
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/pages/yamz236_rk/286.png', expect.anything())
})

test('двойной клик отправляет одну заявку и показывает её номер в чате и истории', async () => {
  let complete!: (response: Response) => void
  const response = new Promise<Response>((resolve) => { complete = resolve })
  const fetcher = vi.fn().mockReturnValue(response)
  const stored = vi.fn().mockResolvedValue([])
  const { card } = await reviewTicket({ confirmTicketDraft: createMechanicApi(fetcher).confirmTicketDraft, listTickets: stored })
  const send = within(card).getByRole<HTMLButtonElement>('button', { name: confirmLabel })
  act(() => {
    fireEvent.click(send)
    fireEvent.click(send)
  })
  expect(send.disabled).toBe(true)
  expect(within(card).getByRole('status').textContent).toBe('Отправляю заявку в ТОиР…')
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets/drafts/draft-1/confirm', expect.objectContaining({
    credentials: 'include', method: 'POST', body: JSON.stringify({ revision: 1 }),
  }))

  complete(Response.json(created))
  const chat = screen.getByRole('region', { name: 'Чат с агентом' })
  const history = screen.getByRole('region', { name: 'История машины' })
  expect(await within(chat).findByText('Заявка TKT-0001 создана')).toBeTruthy()
  expect(within(history).getByText('TKT-0001')).toBeTruthy()
  expect(screen.queryByRole('button', { name: confirmLabel })).toBeNull()
  await waitFor(() => expect(stored).toHaveBeenCalledTimes(2))
  expect(fetcher).toHaveBeenCalledTimes(1)
})

test('показывает номер ранее созданной заявки из истории по выбранной проверке', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json([storedTicket]))
  openPage({ listTickets: createMechanicApi(fetcher).listTickets })
  const chat = await screen.findByRole('region', { name: 'Чат с агентом' })
  const history = screen.getByRole('region', { name: 'История машины' })
  expect(await within(chat).findByText('Заявка TKT-0001 создана')).toBeTruthy()
  expect(within(history).getByText('TKT-0001')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets?vehicle_id=T792HO98', expect.objectContaining({
    credentials: 'include', signal: expect.any(AbortSignal),
  }))

  fireEvent.change(screen.getByRole('combobox', { name: 'Проверка' }), { target: { value: 'S-0042' } })
  expect(within(screen.getByRole('region', { name: 'Чат с агентом' })).queryByText('Заявка TKT-0001 создана')).toBeNull()
  expect(within(history).getByText('TKT-0001')).toBeTruthy()
})

test('смена срочности сохраняет новую ревизию и ждёт отдельного подтверждения', async () => {
  let finishUpdate!: (result: Response) => void
  const updating = new Promise<Response>((resolve) => { finishUpdate = resolve })
  const fetcher = vi.fn().mockReturnValueOnce(updating).mockResolvedValueOnce(Response.json({ ...created, revision: 2 }))
  const api = createMechanicApi(fetcher)
  const { card } = await reviewTicket({ updateTicketDraft: api.updateTicketDraft, confirmTicketDraft: api.confirmTicketDraft }, {
    ...draft, payload: { ...draft.payload, spare_parts: [] },
  })

  const urgency = within(card).getByRole<HTMLSelectElement>('combobox', { name: 'Срочность' })
  const send = within(card).getByRole<HTMLButtonElement>('button', { name: confirmLabel })
  expect(Array.from(urgency.options, ({ value }) => value)).toEqual(['low', 'medium', 'high'])
  expect(within(card).getByText('По руководству не требуются / уточнить при дефектовке')).toBeTruthy()
  fireEvent.change(urgency, { target: { value: 'medium' } })
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets/drafts/draft-1', expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ revision: 1, urgency_override: 'medium' }),
  }))
  expect(send.disabled).toBe(true)
  fireEvent.click(send)
  finishUpdate(Response.json({ ...draft, revision: 2, urgency: 'medium', payload: { ...draft.payload, urgency: 'medium', spare_parts: [] } }))

  await within(card).findByText('Срочность изменена. Проверьте и подтвердите заявку.')
  expect(urgency.value).toBe('medium')
  expect(send.disabled).toBe(false)
  expect(fetcher).toHaveBeenCalledTimes(1)
  fireEvent.click(send)
  expect(fetcher).toHaveBeenNthCalledWith(2, '/api/tickets/drafts/draft-1/confirm', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ revision: 2 }),
  }))
  expect(await screen.findByText('Заявка TKT-0001 создана')).toBeTruthy()
})

test('после failed показывает ошибку и требует подготовить и подтвердить новую ревизию', async () => {
  const confirmTicketDraft = vi.fn()
    .mockResolvedValueOnce({ ...created, state: 'failed', ticket_id: null, message: 'ТОиР временно недоступен.' })
    .mockResolvedValueOnce({ ...created, revision: 2 })
  const updateTicketDraft = vi.fn().mockResolvedValue({ ...draft, revision: 2 })
  const { card } = await reviewTicket({ confirmTicketDraft, updateTicketDraft })
  fireEvent.click(within(card).getByRole('button', { name: confirmLabel }))
  expect((await within(card).findByRole('alert')).textContent).toBe('ТОиР временно недоступен.')
  expect(within(card).queryByRole('button', { name: confirmLabel })).toBeNull()

  fireEvent.click(within(card).getByRole('button', { name: 'Подготовить к повторной отправке' }))
  expect(updateTicketDraft).toHaveBeenCalledExactlyOnceWith('draft-1', { revision: 1, urgency_override: null })
  const send = await within(card).findByRole('button', { name: confirmLabel })
  expect(confirmTicketDraft).toHaveBeenCalledTimes(1)
  fireEvent.click(send)
  expect(confirmTicketDraft).toHaveBeenNthCalledWith(2, 'draft-1', { revision: 2 })
  expect(await screen.findByText('Заявка TKT-0001 создана')).toBeTruthy()
})

test.each([
  ['ответ unknown', () => Promise.resolve({ ...created, state: 'unknown', ticket_id: null } satisfies TicketConfirmation)],
  ['обрыв соединения', () => Promise.reject(new TypeError())],
] as const)('при неизвестном результате (%s) блокирует повторную отправку', async (_case, confirm) => {
  const confirmTicketDraft = vi.fn(confirm)
  const { card } = await reviewTicket({ confirmTicketDraft })
  fireEvent.click(within(card).getByRole('button', { name: confirmLabel }))
  expect((await within(card).findByRole('alert')).textContent).toBe('Результат отправки неизвестен, проверьте в ТОиР')
  expect(within(card).queryByRole('button', { name: confirmLabel })).toBeNull()
  expect(within(card).getByRole<HTMLSelectElement>('combobox', { name: 'Срочность' }).disabled).toBe(true)

  const selection = screen.getByRole('combobox', { name: 'Проверка' })
  fireEvent.change(selection, { target: { value: 'S-0042' } })
  fireEvent.change(selection, { target: { value: 'S-0043' } })
  const reopened = await screen.findByRole('region', { name: 'Карточка заявки' })
  expect(within(reopened).getByText('Результат отправки неизвестен, проверьте в ТОиР')).toBeTruthy()
  expect(confirmTicketDraft).toHaveBeenCalledTimes(1)
})
