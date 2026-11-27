import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ApiError } from '../application/ports'
import type { MechanicApi } from '../application/ports'
import type { AgentAnswer, AgentEvent, Verdict } from '../domain/agent'
import type { SessionState } from '../domain/diagnosis'
import type { TicketConfirmation, TicketDraft, TicketSummary } from '../domain/ticket'
import type { VehicleCheck, VehicleDetail, VehicleListItem } from '../domain/vehicle'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { createBrowserSpeechInput } from '../infrastructure/speech/browserSpeechInput'
import { App } from './App'
import { marketOffersFixture, pricedOffer } from './costsFixtures'
import { fleetFixture, priorityVehicle } from './fleetFixtures'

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

const listVehicle: VehicleListItem = {
  ...vehicle, last_anomaly_type: latest.anomaly_type, last_anomaly_score: latest.anomaly_score,
  recent_scores: [], ticket_ids: [], needs_toir_check: false,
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
const missingInstruction = 'Заявка недоступна: в руководстве на этот двигатель не найдены ремонтные операции по коду. ' +
  'Выполните проверки по руководству и после осмотра уточните дефект и объём ремонта.'

const emptyState: SessionState = {
  verdict: null, injection_detected: false, inspection_confirmed: false,
  ticket_allowed: false, ticket_block_reason: null, draft: null,
}

function chatEvents(...events: AgentEvent[]): MechanicApi['chat'] {
  return vi.fn(async function* () {
    yield* events
    yield done
  })
}

function openPage(overrides: Partial<MechanicApi> = {}, path = '/mechanic/T792HO98') {
  window.history.replaceState(null, '', path)
  const snapshots = new Map<string, SessionState>()
  const chat = overrides.chat ?? chatEvents()
  const confirmInspection = overrides.confirmInspection ?? vi.fn().mockResolvedValue({ inspection_confirmed: true })
  const api: MechanicApi = {
    recordPageview: vi.fn().mockResolvedValue(undefined),
    listAccessEvents: vi.fn(),
    listAccessVisits: vi.fn(),
    listAdminRequests: vi.fn(),
    getAdminRequest: vi.fn(),
    listAdminSignals: vi.fn(),
    resolveAdminSignal: vi.fn(),
    getAdminSummary: vi.fn(),
    getSession: vi.fn().mockResolvedValue({ login: 'mechanic', role: 'mechanic', consentGranted: true }),
    login: vi.fn(),
    acceptConsent: vi.fn(),
    logout: vi.fn(),
    listVehicles: vi.fn().mockResolvedValue([
      listVehicle, { ...listVehicle, vehicle_id: 'H142OX78', garage_no: 'Г-113', triage: 'attention' },
    ]),
    getVehicle: vi.fn().mockResolvedValue(vehicle),
    getSessionState: vi.fn(async ({ session_id }) => snapshots.get(session_id) ?? emptyState),
    getVehicleHistory: vi.fn().mockResolvedValue({
      vehicle, checks: vehicle.sessions, tickets: [],
      trend: { points: vehicle.sessions, threshold: 0.5, grey_zone: [0.3, 0.5], observation: '' },
    }),
    getVehicleResume: vi.fn().mockResolvedValue({ exchanges: [], open_drafts: [], tickets: [] }),
    getFleet: vi.fn(),
    getCosts: vi.fn(),
    setFleetPrice: vi.fn(),
    deleteFleetPrice: vi.fn(),
    getPartOffers: vi.fn(),
    acceptPartOffer: vi.fn(),
    getNmckCsv: vi.fn(),
    listAudit: vi.fn(),
    getChatMessages: vi.fn().mockResolvedValue([]),
    getPdfPage: vi.fn(),
    listTickets: vi.fn().mockResolvedValue([]),
    updateTicketDraft: vi.fn(),
    confirmTicketDraft: vi.fn(),
    ...overrides,
    confirmInspection: vi.fn(async (request, signal) => {
      const result = await confirmInspection(request, signal)
      const state = snapshots.get(request.session_id)
      if (state?.verdict) snapshots.set(request.session_id, {
        ...state, verdict: { ...state.verdict, inspection_confirmed: true },
        inspection_confirmed: true, ticket_allowed: true, ticket_block_reason: null,
      })
      return result
    }),
    chat: vi.fn(async function* (request, signal) {
      for await (const event of chat(request, signal)) {
        const state = snapshots.get(request.session_id) ?? emptyState
        if (event.event === 'verdict') {
          const incoming = event.data
          const reason = incoming.reasons.includes('Код требует проверки.')
            ? 'Код не соответствует конструкции двигателя — заявка недоступна до решения главного механика'
            : incoming.color === 'yellow_preliminary' ? 'Подтвердите осмотр' : null
          snapshots.set(request.session_id, {
            ...state, verdict: incoming, inspection_confirmed: incoming.inspection_confirmed,
            ticket_allowed: incoming.color === 'red', ticket_block_reason: reason,
          })
        }
        if (event.event === 'injection_warning') snapshots.set(request.session_id, { ...state, injection_detected: true })
        if (event.event === 'ticket_draft') snapshots.set(request.session_id, { ...state, draft: event.data })
        yield event
      }
    }),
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

test('скрывает блок передачи смены, если история машины пуста', async () => {
  const api = openPage()
  await screen.findByRole('heading', { name: 'Быстрые вопросы' })
  await waitFor(() => expect(api.getVehicleResume).toHaveBeenCalledWith('T792HO98', expect.any(AbortSignal)))
  expect(screen.queryByRole('heading', { name: 'На чём остановились' })).toBeNull()
})

test('показывает передачу смены над диагностикой и отправляет быстрый вопрос', async () => {
  const date = '2026-11-27T08:20:00Z'
  const api = openPage({
    getVehicleResume: vi.fn().mockResolvedValue({
      exchanges: [{
        id: 7, created_at: date, login: 'night-shift', session_id: 'S-0042',
        anomaly_type: 'F02', anomaly_title: 'Низкое давление масла',
        question: 'Что проверили?', status: 'answered', summary: 'Давление масла проверили.',
        inspection_confirmed: true, draft_id: null, ticket_id: null,
      }],
      open_drafts: [{
        draft_id: 'draft-7', ticket_id: null, session_id: 'S-0042',
        anomaly_type: 'F02', state: 'draft', created_at: date, created_by: 'draft-author',
      }],
      tickets: [{
        draft_id: 'draft-8', ticket_id: 'TKT-0007', session_id: 'S-0042',
        anomaly_type: 'F02', state: 'created', created_at: date, created_by: 'ticket-author',
      }],
    }),
    chat: chatEvents({
      event: 'answer', data: {
        kind: 'direct', sections: { answer: 'В прошлой смене проверили давление масла.' },
        status: 'answered', source: 'vehicle_memory', citations: [], refusal_reason: null,
      },
    }),
  })
  const panel = await screen.findByRole('region', { name: 'На чём остановились' })
  expect(panel.querySelector('time')?.dateTime).toBe(date)
  for (const text of [
    'night-shift', 'Низкое давление масла', 'Что проверили?', 'Ответ дан',
    'Давление масла проверили.', 'Дефект подтверждён осмотром', 'draft-7', 'TKT-0007',
    'draft-author', 'ticket-author',
  ]) expect(within(panel).getByText(text, { exact: false })).toBeTruthy()
  const diagnosis = screen.getByRole('button', { name: diagnosisLabel })
  expect(panel.compareDocumentPosition(diagnosis) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  const recall = screen.getByRole<HTMLButtonElement>('button', { name: 'На чём остановились?' })
  await waitFor(() => expect(recall.disabled).toBe(false))
  fireEvent.click(recall)
  expect(api.chat).toHaveBeenCalledWith(expect.objectContaining({ message: 'На чём остановились?' }), expect.any(AbortSignal))
  expect(await screen.findByText('Из истории общения по машине')).toBeTruthy()
  expect(api.getVehicleResume).toHaveBeenCalledTimes(2)
})

test('показывает незавершённую сверку ТОиР в передаче смены даже без номера заявки', async () => {
  const resume = {
    exchanges: [], open_drafts: [], tickets: [],
    pending_reconciliation: [{
      draft_id: 'pending-toir', ticket_id: null, session_id: latest.session_id, anomaly_type: 'F02',
      state: 'unknown', created_at: latest.checked_at, created_by: 'night-shift',
    }],
  }
  openPage({ getVehicleResume: vi.fn().mockResolvedValue(resume) })
  const panel = await screen.findByRole('region', { name: 'На чём остановились' })
  expect(within(panel).getByText('Требует сверки с ТОиР')).toBeTruthy()
  expect(within(panel).getByText('pending-toir')).toBeTruthy()
})

test('показывает в передаче смены автора и время регистрации заявки', async () => {
  openPage({ getVehicleResume: vi.fn().mockResolvedValue({
    exchanges: [], open_drafts: [],
    tickets: [{
      draft_id: 'registered-draft', ticket_id: 'TKT-0120', session_id: latest.session_id, anomaly_type: 'F02',
      state: 'created', created_at: latest.checked_at, created_by: 'morning-shift',
    }],
  }) })
  const panel = await screen.findByRole('region', { name: 'На чём остановились' })
  const entry = within(panel).getByRole('listitem')
  expect(within(entry).getByText('morning-shift', { exact: false })).toBeTruthy()
  expect(entry.querySelector('time')?.dateTime).toBe(latest.checked_at)
})

const partsOffers: Extract<AgentEvent, { event: 'parts_offers' }> = {
  event: 'parts_offers',
  data: {
    designation: '236-1003014-И3',
    offers: [
      { title: 'Головка <b>цилиндров</b>', url: 'https://shop.example/part', domain: 'shop.example', snippet: '<img src=x onerror=alert(1)> В сборе' },
      { title: 'Некорректное предложение', url: 'javascript:void(0)', domain: 'invalid.example', snippet: '' },
    ],
  },
}

test.each(['поток', 'история'])('показывает безопасные ссылки на запчасти и пометку в ответе (%s)', async (source) => {
  if (source === 'поток') {
    openPage({ chat: chatEvents(partsOffers, { event: 'answer', data: directAnswer }) })
    await ask('Где купить 236-1003014-И3?')
  } else {
    openPage({
      getChatMessages: vi.fn().mockResolvedValue([{
        role: 'agent',
        text: directAnswer.sections.answer,
        answer: { ...directAnswer, parts_offers: [partsOffers.data] },
        created_at: '2026-11-26T00:00:00Z',
      }]),
    })
  }
  const article = within(await screen.findByRole('article', { name: 'Агент' }))
  expect(await article.findByRole('heading', { name: 'Где найти: 236-1003014-И3' })).toBeTruthy()
  const link = article.getByRole('link', { name: 'Головка <b>цилиндров</b>' })
  expect(link.getAttribute('href')).toBe('https://shop.example/part')
  expect(link.getAttribute('target')).toBe('_blank')
  expect(link.getAttribute('rel')).toBe('noopener noreferrer')
  expect(article.getByText('shop.example')).toBeTruthy()
  expect(article.getByText('<img src=x onerror=alert(1)> В сборе')).toBeTruthy()
  expect(article.queryByRole('img')).toBeNull()
  expect(article.queryByRole('link', { name: 'Некорректное предложение' })).toBeNull()
  expect(article.getByText('Найдено в интернете, не проверено. Цены и наличие уточняйте у продавца')).toBeTruthy()
})

test('сообщает о недоступности поиска в ответе и сохраняет текст ответа', async () => {
  const message = 'Поиск запчастей сейчас недоступен'
  openPage({ chat: chatEvents({ event: 'answer', data: { ...directAnswer, parts_search_notice: message } }) })
  await ask('Где купить 236-1003014-И3?')

  expect(await screen.findByText(message)).toBeTruthy()
  expect(screen.getByText(directAnswer.sections.answer ?? '')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

class FakeSpeechRecognition {
  static instance: FakeSpeechRecognition | undefined
  lang = ''
  continuous = true
  interimResults = false
  onresult?: (event: { results: Array<{ 0: { transcript: string }; isFinal: boolean }> }) => void
  onerror?: (event: { error: string }) => void
  onend?: () => void
  start = vi.fn()
  stop = vi.fn()
  abort = vi.fn()

  constructor() {
    FakeSpeechRecognition.instance = this
  }

  result(transcript: string, isFinal: boolean) {
    this.onresult?.({ results: [{ 0: { transcript }, isFinal }] })
  }
}

function enableSpeech(name: 'SpeechRecognition' | 'webkitSpeechRecognition' = 'webkitSpeechRecognition') {
  vi.stubGlobal('isSecureContext', true)
  vi.stubGlobal(name, FakeSpeechRecognition)
}

function activeRecognition() {
  const recognition = FakeSpeechRecognition.instance
  if (!recognition) throw new Error('Запись не началась.')
  return recognition
}

async function startVoiceInput() {
  const button = await screen.findByRole<HTMLButtonElement>('button', { name: 'Голосовой ввод' })
  await waitFor(() => expect(button.disabled).toBe(false))
  fireEvent.click(button)
  const proceed = screen.queryByRole('button', { name: 'Начать запись' })
  if (proceed) fireEvent.click(proceed)
  return activeRecognition()
}

afterEach(() => {
  cleanup()
  sessionStorage.clear()
  FakeSpeechRecognition.instance = undefined
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

test.each([undefined, 'no-speech', 'aborted'])('адаптер завершает запись с промежуточным текстом (%s)', (error) => {
  enableSpeech()
  const onTranscript = vi.fn()
  const onEnd = vi.fn()
  const onError = vi.fn()
  createBrowserSpeechInput().createSession({ onTranscript, onEnd, onError }).start()
  const recognition = activeRecognition()

  recognition.result('Как', false)
  recognition.onresult?.({ results: [
    { 0: { transcript: ' Как ' }, isFinal: false },
    { 0: { transcript: 'проверить масло? ' }, isFinal: false },
  ] })
  expect(onTranscript).toHaveBeenLastCalledWith('Как проверить масло?')

  if (error) recognition.onerror?.({ error })
  recognition.onend?.()

  expect(onError).not.toHaveBeenCalled()
  expect(onEnd).toHaveBeenCalledExactlyOnceWith('Как проверить масло?')
})

test('первое нажатие объясняет распознавание браузером и автоотправку до включения микрофона', async () => {
  enableSpeech()
  const api = openPage()
  const voice = await screen.findByRole<HTMLButtonElement>('button', { name: 'Голосовой ввод' })
  await waitFor(() => expect(voice.disabled).toBe(false))
  fireEvent.click(voice)

  const start = screen.getByRole('button', { name: 'Начать запись' })
  expect(start).toBe(document.activeElement)
  expect(screen.getByText(/Речь распознаёт браузер\. Через 1,5 с после записи вопрос отправится автоматически/)).toBeTruthy()
  expect(FakeSpeechRecognition.instance).toBeUndefined()
  fireEvent.click(screen.getByRole('button', { name: 'Отмена' }))
  expect(FakeSpeechRecognition.instance).toBeUndefined()
  expect(api.chat).not.toHaveBeenCalled()

  const first = await startVoiceInput()
  expect(first.start).toHaveBeenCalledOnce()
  act(() => first.onerror?.({ error: 'not-allowed' }))
  fireEvent.click(screen.getByRole('button', { name: 'Голосовой ввод' }))
  expect(screen.queryByRole('button', { name: 'Начать запись' })).toBeNull()
  expect(FakeSpeechRecognition.instance).not.toBe(first)
})

test.each([
  ['ошибка модели', chatEvents({ event: 'error', data: { message: 'Ollama вернул HTTP 503.' } }), 'Агент временно недоступен. Попробуйте позже.'],
  ['обрыв сети', vi.fn(async function* (): AsyncGenerator<AgentEvent> { yield* []; throw new TypeError('Failed to fetch') }),
    'Не удалось связаться с сервером. Попробуйте ещё раз.'],
  ['ошибка формата', chatEvents({ event: 'error', data: { message: 'Некорректный session_id' } }),
    'Не удалось получить ответ. Попробуйте ещё раз.'],
] as const)('чат показывает короткую русскую ошибку (%s)', async (_case, chat, message) => {
  openPage({ chat })
  await ask('Что показала проверка?')
  expect((await screen.findByRole('alert')).textContent).toBe(message)
})

test('чат показывает detail при исчерпании дневного лимита', async () => {
  const detail = 'Дневной лимит вопросов исчерпан. Попробуйте завтра.'
  const fetcher = vi.fn(async () => Response.json({ detail }, { status: 429, headers: { 'Retry-After': '120' } }))
  openPage({ chat: createMechanicApi(fetcher).chat })

  await ask('Что показала проверка?')

  expect((await screen.findByRole('alert')).textContent).toBe(detail)
  expect(fetcher).toHaveBeenCalledOnce()
})

test.each([
  ['webkitSpeechRecognition', 'получить результат диагностики'],
  ['SpeechRecognition', 'создай заявку'],
] as const)('показывает промежуточный текст и отправляет вопрос из %s через 1,5 с', async (name, message) => {
  enableSpeech(name)
  const api = openPage()
  const recognition = await startVoiceInput()
  vi.useFakeTimers()
  expect(recognition.start).toHaveBeenCalledOnce()
  expect(recognition.lang).toBe('ru-RU')
  expect(recognition.interimResults).toBe(true)
  expect(recognition.continuous).toBe(false)
  expect(screen.getByText('Идёт запись…')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Остановить' })).toBeTruthy()

  const question = screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Вопрос агенту' })
  const interim = message.split(' ')[0]
  act(() => recognition.result(interim, false))
  expect(question.value).toBe(interim)
  expect(api.chat).not.toHaveBeenCalled()

  act(() => {
    recognition.result(message, true)
    recognition.onend?.()
  })
  expect(question.value).toBe(message)
  expect(screen.queryByText('Идёт запись…')).toBeNull()
  expect(screen.getByRole('button', { name: 'Отмена' })).toBeTruthy()
  await act(async () => { vi.advanceTimersByTime(1499) })
  expect(api.chat).not.toHaveBeenCalled()
  await act(async () => { vi.advanceTimersByTime(1) })
  expect(api.chat).toHaveBeenCalledExactlyOnceWith({
    vehicle_id: vehicle.vehicle_id, session_id: latest.session_id, message, draft_requested: false,
  }, expect.any(AbortSignal))
  expect(question.value).toBe('')
})

test('останавливает запись и оставляет распознанный вопрос после отмены автоотправки', async () => {
  enableSpeech()
  const api = openPage()
  const recognition = await startVoiceInput()
  vi.useFakeTimers()
  fireEvent.click(screen.getByRole('button', { name: 'Остановить' }))
  expect(recognition.stop).toHaveBeenCalledOnce()

  const message = 'Как проверить давление масла?'
  act(() => {
    recognition.result(message, true)
    recognition.onend?.()
  })
  fireEvent.click(screen.getByRole('button', { name: 'Отмена' }))
  await act(async () => { vi.advanceTimersByTime(1500) })
  expect(api.chat).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: 'Отмена' })).toBeNull()
  expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Вопрос агенту' }).value).toBe(message)
})

test.each([undefined, 'no-speech', 'aborted'])('автоотправляет промежуточный текст после остановки записи (%s)', async (error) => {
  enableSpeech()
  const api = openPage()
  const recognition = await startVoiceInput()
  vi.useFakeTimers()
  const message = 'Как проверить давление масла?'
  act(() => recognition.result(message, false))
  fireEvent.click(screen.getByRole('button', { name: 'Остановить' }))
  act(() => {
    if (error) recognition.onerror?.({ error })
    recognition.onend?.()
  })

  expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Вопрос агенту' }).value).toBe(message)
  expect(screen.getByText('Автоотправка через 1,5 с.')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
  await act(async () => { vi.advanceTimersByTime(1499) })
  expect(api.chat).not.toHaveBeenCalled()
  await act(async () => { vi.advanceTimersByTime(1) })
  expect(api.chat).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ message }), expect.any(AbortSignal))
})

test.each([undefined, 'no-speech'])('показывает ошибку распознавания при пустом результате (%s)', async (error) => {
  enableSpeech()
  const api = openPage()
  const recognition = await startVoiceInput()
  vi.useFakeTimers()
  act(() => {
    recognition.result('  ', false)
    if (error) recognition.onerror?.({ error })
    recognition.onend?.()
  })

  expect(screen.getByRole('alert').textContent).toBe('Не удалось распознать речь. Попробуйте ещё раз.')
  expect(screen.queryByText('Автоотправка через 1,5 с.')).toBeNull()
  await act(async () => { vi.advanceTimersByTime(1500) })
  expect(api.chat).not.toHaveBeenCalled()
})

test('добавляет распознанную речь к черновику и отменяет автоотправку при редактировании', async () => {
  enableSpeech()
  const api = openPage()
  const question = await screen.findByRole<HTMLTextAreaElement>('textbox', { name: 'Вопрос агенту' })
  fireEvent.change(question, { target: { value: 'Подскажите,' } })
  const recognition = await startVoiceInput()
  vi.useFakeTimers()
  act(() => {
    recognition.result('как проверить масло?', true)
    recognition.onend?.()
  })
  expect(question.value).toBe('Подскажите, как проверить масло?')

  const edited = 'Подскажите, как проверить давление масла?'
  fireEvent.change(question, { target: { value: edited } })
  expect(screen.queryByRole('button', { name: 'Отмена' })).toBeNull()
  await act(async () => { vi.advanceTimersByTime(1500) })
  expect(api.chat).not.toHaveBeenCalled()
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Отправить' })) })
  expect(api.chat).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ message: edited }), expect.any(AbortSignal))
})

test('скрывает кнопку и оставляет подсказку, если голосовой ввод не поддерживается', async () => {
  vi.stubGlobal('isSecureContext', true)
  vi.stubGlobal('SpeechRecognition', undefined)
  vi.stubGlobal('webkitSpeechRecognition', undefined)
  const api = openPage()
  expect(await screen.findByText('Браузер не поддерживает голосовой ввод. Введите вопрос вручную.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Голосовой ввод' })).toBeNull()
  await ask('Где проверить давление масла?')
  expect(api.chat).toHaveBeenCalledOnce()
})

test.each([
  ['not-allowed', 'Нет доступа к микрофону. Разрешите доступ в настройках браузера.'],
  ['audio-capture', 'Микрофон недоступен. Проверьте, что он подключён.'],
  ['network', 'Не удалось включить распознавание речи. Попробуйте ещё раз или введите вопрос вручную.'],
])('показывает ошибку %s и не отправляет промежуточный текст', async (error, message) => {
  enableSpeech()
  const api = openPage()
  const recognition = await startVoiceInput()
  vi.useFakeTimers()
  act(() => {
    recognition.result('Где', false)
    recognition.onerror?.({ error })
    recognition.onend?.()
  })
  expect(screen.getByRole('alert').textContent).toBe(message)
  expect(screen.getByRole('button', { name: 'Голосовой ввод' })).toBeTruthy()
  await act(async () => { vi.advanceTimersByTime(1500) })
  expect(api.chat).not.toHaveBeenCalled()
})

test('объясняет недоступность микрофона при незащищённом подключении', async () => {
  enableSpeech()
  vi.stubGlobal('isSecureContext', false)
  openPage()
  expect(await screen.findByText('Микрофон недоступен при незащищённом подключении. Введите вопрос вручную.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Голосовой ввод' })).toBeNull()
})

test('прекращает запись при переходе к истории машины', async () => {
  enableSpeech()
  const api = openPage()
  const recognition = await startVoiceInput()
  fireEvent.click(screen.getByRole('tab', { name: 'История машины' }))
  expect(recognition.abort).toHaveBeenCalledOnce()
  await act(async () => {
    recognition.result('Получить результат диагностики', true)
    recognition.onend?.()
  })
  fireEvent.click(screen.getByRole('tab', { name: 'Диагностика' }))
  expect(screen.queryByRole('button', { name: 'Отмена' })).toBeNull()
  expect(api.chat).not.toHaveBeenCalled()
})

test('находит машину по госномеру и гаражному номеру, открывает последнюю проверку', async () => {
  const api = openPage({}, '/mechanic')
  const otherPlate = /Н 142 ОХ 78/
  const selectedPlate = /Т 792 НО 98/
  await screen.findByRole('link', { name: otherPlate })
  expect(screen.getByText('Какую машину проверяем?')).toBeTruthy()
  const selectedCard = screen.getByRole('link', { name: selectedPlate })
  expect(within(selectedCard).getByRole('img', { name: 'Госномер Т 792 НО 98' })).toBeTruthy()
  expect(within(selectedCard).getByText('Карантин')).toBeTruthy()
  expect(await within(selectedCard).findByText('F02 · 0,85')).toBeTruthy()
  const quarantine = screen.getByRole('button', { name: 'Карантин' })
  fireEvent.click(quarantine)
  expect(quarantine.getAttribute('aria-pressed')).toBe('true')
  expect(screen.queryByRole('link', { name: otherPlate })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Все' }))
  expect(screen.getByRole('link', { name: otherPlate })).toBeTruthy()
  const search = screen.getByRole('searchbox', { name: 'Госномер или гаражный номер' })

  for (const query of ['г 112', 'Т792', 'T792']) {
    fireEvent.change(search, { target: { value: query } })
    expect(screen.queryByRole('link', { name: otherPlate })).toBeNull()
    expect(screen.getByRole('link', { name: /Т 792 НО 98.*Карантин.*ЯМЗ-236М2/ })).toBeTruthy()
  }

  fireEvent.click(screen.getByRole('link', { name: selectedPlate }))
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

test('фильтр «Нет проверок» показывает машину со статусом attention и без проверок', async () => {
  openPage({
    listVehicles: vi.fn().mockResolvedValue([listVehicle, {
      ...listVehicle, vehicle_id: 'H142OX78', triage: 'attention',
      last_status: null, last_session_id: null, last_checked_at: null,
      last_anomaly_type: null, last_anomaly_score: null,
    }]),
  }, '/mechanic')

  const filter = await screen.findByRole('button', { name: 'Нет проверок' })
  fireEvent.click(filter)

  expect(filter.getAttribute('aria-pressed')).toBe('true')
  expect(within(screen.getByRole('link', { name: /Н 142 ОХ 78/ })).getByText('Нет проверок')).toBeTruthy()
  expect(screen.queryByRole('link', { name: /Т 792 НО 98/ })).toBeNull()
})

test('вкладка истории показывает проверки, заявки, порог, серую зону и пропуск, а чат сохраняет вопрос', async () => {
  const fixture = fleetFixture({ role: 'mechanic' })
  fixture.createTicket()
  const fetcher = vi.fn(async (url: RequestInfo | URL) => fixture.response(String(url)))
  const { getVehicle, getVehicleHistory } = createMechanicApi(fetcher)
  const api = openPage({ getVehicle, getVehicleHistory }, `/mechanic/${priorityVehicle.vehicle_id}`)
  const question = 'что было раньше с этой машиной?'
  const checks = await screen.findByRole('combobox', { name: 'Проверка' })
  fireEvent.change(checks, { target: { value: 'S-004' } })
  fireEvent.change(screen.getByRole('textbox', { name: 'Вопрос агенту' }), { target: { value: question } })
  expect(fetcher).not.toHaveBeenCalledWith(expect.stringMatching(/\/history$/), expect.anything())

  const historyTab = screen.getByRole('tab', { name: 'История машины' })
  fireEvent.click(historyTab)
  expect(historyTab.getAttribute('aria-selected')).toBe('true')
  expect(screen.queryByRole('textbox', { name: 'Вопрос агенту' })).toBeNull()
  const panel = within(screen.getByRole('tabpanel', { name: 'История машины' }))
  const table = within(await panel.findByRole('table', { name: 'История проверок' }))
  expect(fetcher).toHaveBeenCalledWith(`/api/vehicles/${priorityVehicle.vehicle_id}/history`, expect.anything())

  const row = within(table.getByRole('row', { name: /S-005/ }))
  for (const value of ['Отклонение', 'F02 · Низкое давление масла', '0,92', /91\s*%/, 'Хорошее']) {
    expect(row.getByRole('cell', { name: value })).toBeTruthy()
  }
  expect(row.getByRole('time').getAttribute('datetime')).toBe(priorityVehicle.last_checked_at)
  const failed = within(table.getByRole('row', { name: /S-003/ }))
  expect(failed.getByRole('cell', { name: 'Сбой записи' })).toBeTruthy()
  expect(failed.getAllByRole('cell', { name: '—' })).toHaveLength(3)
  expect(failed.getByRole('cell', { name: 'Плохое' })).toBeTruthy()

  const tickets = within(panel.getByRole('region', { name: 'Заявки в ТОиР' }))
  expect(tickets.getByText('TKT-0042')).toBeTruthy()
  expect(tickets.getByText('Создана')).toBeTruthy()

  const chart = panel.getByRole('figure', { name: 'Динамика показателя отклонения' })
  for (const text of ['Показатель', 'Порог 0,5', 'Серая зона 0,3–0,5', /Сбой записи · S-003/, 'Показатель вырос с 0,39 до 0,92.']) {
    expect(within(chart).getByText(text)).toBeTruthy()
  }
  expect(chart.querySelector('.trend-threshold')).toBeTruthy()
  expect(chart.querySelector('.trend-grey-zone')).toBeTruthy()
  expect(chart.querySelectorAll('.trend-gap')).toHaveLength(1)
  expect(chart.querySelector('.recharts-line-curve')?.getAttribute('d')?.match(/M/g)).toHaveLength(2)
  expect(chart.querySelectorAll('.recharts-line-dot')).toHaveLength(4)

  fireEvent.keyDown(historyTab, { key: 'ArrowLeft' })
  const diagnosisTab = screen.getByRole('tab', { name: 'Диагностика' })
  expect(document.activeElement).toBe(diagnosisTab)
  expect(diagnosisTab.getAttribute('aria-selected')).toBe('true')
  expect(screen.getByRole<HTMLSelectElement>('combobox', { name: 'Проверка' }).value).toBe('S-004')
  expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Вопрос агенту' }).value).toBe(question)
  const send = screen.getByRole<HTMLButtonElement>('button', { name: 'Отправить' })
  await waitFor(() => expect(send.disabled).toBe(false))
  fireEvent.click(send)
  expect(api.chat).toHaveBeenCalledExactlyOnceWith({
    vehicle_id: priorityVehicle.vehicle_id, session_id: 'S-004', message: question, draft_requested: false,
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
  const card = within(screen.getByRole('region', { name: title }))
  expect(card.getByRole('img', {
    name: status === 'check_failed' ? /Уровень отклонения недоступен/ : /Уровень отклонения 0,85 при пороге 0,5/,
  })).toBeTruthy()
  expect(card.getByRole('img', { name: /Динамика уровня отклонения/ })).toBeTruthy()
  expect(card.getByText('Это наблюдение, не прогноз.')).toBeTruthy()
  expect(screen.getByText('Осмотрите узел.')).toBeTruthy()
  expect(Boolean(screen.queryByRole('button', { name: ticketLabel }))).toBe(canRequest)
  if (color === 'red') expect(screen.getByText(/Риск при эксплуатации/)).toBeTruthy()
  if (color === 'yellow_preliminary') {
    expect(card.getByText(/^Уверенность: 91\s*% · порог 60\s*%$/)).toBeTruthy()
    expect(card.getByText('В записи есть помехи')).toBeTruthy()
    expect(await card.findByText('Из-за помех вердикт предварительный: сначала осмотр, потом заявка')).toBeTruthy()
    expect(card.queryByText(/Ниже порога/)).toBeNull()
  } else {
    expect(screen.queryByRole('button', { name: inspectionLabel })).toBeNull()
  }
})

test.each([
  [0.58, '58', 'good', 'Ниже порога — вердикт предварительный: сначала осмотр, потом заявка'],
  [0.59999, '59,99', 'warning', 'Ниже порога — вердикт предварительный: сначала осмотр, потом заявка'],
  [0.6, '60', 'good', null],
] as const)('сравнивает уверенность %s с порогом без округления вверх', async (confidence, percent, signal_quality, notice) => {
  openPage({
    chat: chatEvents({
      event: 'verdict', data: { ...verdict, confidence, signal_quality, color: notice ? 'yellow_preliminary' : 'red' },
    }),
  })
  await diagnose()

  const card = within(await screen.findByRole('region', { name: /Предварительно: модель не уверена|Отклонение: Низкое давление масла/ }))
  expect(card.getByText(new RegExp(`^Уверенность: ${percent}\\s*% · порог 60\\s*%$`))).toBeTruthy()
  if (notice) expect(await card.findByText(notice)).toBeTruthy()
  else expect(card.queryByText(/вердикт предварительный/)).toBeNull()
  if (signal_quality === 'warning') expect(card.getByText('В записи есть помехи')).toBeTruthy()
})

test.each([0.48, 0.49])('предлагает повторить запись при уверенности %s и оставляет осмотр доступным', async (confidence) => {
  openPage({
    chat: chatEvents({
      event: 'verdict',
      data: { ...verdict, confidence, signal_quality: 'warning', color: 'yellow_preliminary', rerecord_recommended: true },
    }),
  })
  await diagnose()

  const card = within(await screen.findByRole('region', { name: 'Предварительно: модель не уверена' }))
  expect(card.getByText('Сначала повторите запись. Осмотр узла по-прежнему доступен.')).toBeTruthy()
  expect((await screen.findByRole<HTMLButtonElement>('button', { name: inspectionLabel })).disabled).toBe(false)
  expect(screen.queryByRole('button', { name: ticketLabel })).toBeNull()
})

test('непригодная запись не показывает код, уверенность и возможность создать заявку', async () => {
  openPage({
    chat: chatEvents({
      event: 'verdict', data: { ...verdict, color: 'grey', signal_quality: 'bad' },
    }),
  })
  await diagnose()

  const card = within(await screen.findByRole('region', { name: 'Сбой записи — повторите запись' }))
  expect(card.getByText('Запись непригодна: выводов о двигателе нет, повторите запись')).toBeTruthy()
  expect(card.getByRole('img', { name: /Уровень отклонения недоступен/ })).toBeTruthy()
  expect(card.queryByText('Код F02')).toBeNull()
  expect(card.queryByText(/Уверенность:/)).toBeNull()
  expect(screen.queryByRole('button', { name: ticketLabel })).toBeNull()
})

test('K354KC98/S-0087: неприменимый код имеет собственный заголовок при уверенности 94 %', async () => {
  const plate = 'K354KC98'
  const session = 'S-0087'
  const check = { ...latest, session_id: session, anomaly_type: 'F12', anomaly_title: 'Неисправность зажигания', confidence: 0.94 }
  openPage({
    getVehicle: vi.fn().mockResolvedValue({ ...vehicle, vehicle_id: plate, last_session_id: session, engine_model: 'ЯМЗ-536', sessions: [check] }),
    chat: chatEvents(
      { event: 'verdict', data: {
        ...verdict, ...check, vehicle_id: plate, color: 'yellow_preliminary',
        reasons: ['Код требует проверки.', 'У дизеля нет системы искрового зажигания.',
          'Проверьте карточку машины и комплектацию. Осмотрите узел по симптомам.'],
      } },
      { event: 'injection_warning', data: { message: 'Посторонняя команда проигнорирована.' } },
      { event: 'answer', data: {
        kind: 'diagnostic',
        sections: { checks: '1. Проверьте давление.\n2. Осмотрите фильтр.', repair: '- Замените фильтр.' },
        citations: [citation],
        refusal_reason: null,
      } },
    ),
  }, `/mechanic/${plate}?session_id=${session}`)
  await diagnose()

  const banner = await screen.findByRole('alert')
  expect(banner.textContent).toContain('В результатах диагностики обнаружена посторонняя команда')
  expect(within(banner).getByText('Посторонняя команда отброшена')).toBeTruthy()
  expect(screen.getByRole('heading', { name: 'Требует проверки: код не подходит к двигателю' })).toBeTruthy()
  expect(screen.getByText('Проверьте карточку машины и осмотрите узел по симптомам')).toBeTruthy()
  expect(screen.getByText(/Уверенность: 94\s*%/)).toBeTruthy()
  expect(screen.queryByRole('heading', { name: 'Предварительно: модель не уверена' })).toBeNull()
  expect(await screen.findByText(/недоступна до решения главного механика/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: inspectionLabel })).toBeNull()
  expect(screen.queryByRole('button', { name: ticketLabel })).toBeNull()
  expect(screen.getByText('Проверьте давление.')).toBeTruthy()
  expect(screen.getByText('Осмотрите фильтр.')).toBeTruthy()
  expect(screen.getByText('Замените фильтр.')).toBeTruthy()
  expect(within(screen.getByRole('list', { name: 'Источники ответа' })).getByRole('button', { name: citationLabel })).toBeTruthy()
})

test('P854BT78/S-0021: показывает помехи и неприменимость F14 без обещания заявки', async () => {
  const plate = 'P854BT78'
  const session = 'S-0021'
  const check = {
    ...latest, session_id: session, checked_at: '2026-11-01T12:30:00+03:00',
    anomaly_type: 'F14', anomaly_title: 'Цепь ГРМ, гидронатяжитель',
    anomaly_score: 0.69, confidence: 0.66, signal_quality: 'warning',
  } as const satisfies VehicleCheck
  const blockReason = 'Код не соответствует конструкции двигателя по карточке машины — вероятная ошибка модели диагностики. ' +
    'Заявка недоступна до уточнения данных'
  const snapshot: SessionState = {
    ...emptyState,
    verdict: {
      ...verdict, ...check, vehicle_id: plate, color: 'yellow_preliminary',
      reasons: ['Код требует проверки.', 'Код F14 не соответствует двигателю ЯМЗ-236М2 по карточке машины — вероятная ошибка модели диагностики.'],
    },
    ticket_block_reason: blockReason,
  }
  openPage({
    getVehicle: vi.fn().mockResolvedValue({ ...vehicle, vehicle_id: plate, last_session_id: session, sessions: [check] }),
    getSessionState: vi.fn().mockResolvedValue(snapshot),
  }, `/mechanic/${plate}?session_id=${session}`)

  const card = within(await screen.findByRole('region', { name: 'Требует проверки: код не подходит к двигателю' }))
  expect(card.getByText('Код F14')).toBeTruthy()
  expect(card.getByText(/Уверенность: 66\s*%/)).toBeTruthy()
  expect(card.getByText('В записи есть помехи')).toBeTruthy()
  expect(card.getByText('Помехи снижают надёжность проверки.')).toBeTruthy()
  expect(screen.getByText(blockReason)).toBeTruthy()
  expect(screen.queryByText(/сначала осмотр, потом заявка/)).toBeNull()
  expect(screen.queryByRole('button', { name: inspectionLabel })).toBeNull()
  expect(screen.queryByRole('button', { name: ticketLabel })).toBeNull()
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

  expect(screen.queryByRole('button', { name: 'Отправить' })).toBeNull()
  await ask('  Какие проверки нужны?  ')
  expect(within(screen.getByRole('article', { name: 'Механик' })).getByText('Какие проверки нужны?')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith('/api/chat', expect.objectContaining({
    body: JSON.stringify({ vehicle_id: vehicle.vehicle_id, session_id: latest.session_id, message: 'Какие проверки нужны?', draft_requested: false }),
  }))
  emit({ event: 'tool_started', data: { tool: 'get_diagnosis' } })
  const progress = within(await screen.findByRole('region', { name: 'Ход работы агента' }))
  expect(progress.getByText('Получаю результат проверки…')).toBeTruthy()
  emit({ event: 'tool_started', data: { tool: 'search_manual' } })
  expect(await progress.findByText('Ищу в руководстве…')).toBeTruthy()
  expect(progress.getByText('Выполнено')).toBeTruthy()
  expect(progress.getByText('Выполняется')).toBeTruthy()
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
  expect(progress.getAllByText('Выполнено')).toHaveLength(2)
  expect(progress.queryByText('Выполняется')).toBeNull()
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

const nearestFragment = {
  designation: citation.designation,
  pdf_page: citation.pdf_page,
  doc_id: citation.doc_id,
  excerpt: 'Порядок проверки давления масла на прогретом двигателе.',
}
const nearestHeading = 'Ближайшее, что есть в руководстве'

test.each(['поток', 'история'])('показывает бейдж с пояснением и ближайшие разделы (%s)', async (source) => {
  const answer: AgentAnswer = {
    kind: 'direct',
    sections: { answer: 'Точная операция в руководстве не описана.' },
    citations: [],
    refusal_reason: 'low_relevance',
    status: 'not_found',
    nearest: [
      nearestFragment,
      { ...nearestFragment, pdf_page: 287, excerpt: 'Условия проверки.' },
      { ...nearestFragment, pdf_page: 288, excerpt: 'Порядок осмотра.' },
      { ...nearestFragment, pdf_page: 289, excerpt: 'Дополнительный раздел.' },
    ],
  }
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:nearest-page')
    static revokeObjectURL = vi.fn()
  })
  const fetcher = vi.fn(async (path: RequestInfo | URL) => {
    if (path === '/api/chat') return new Response(
      `event: answer\ndata: ${JSON.stringify(answer)}\n\nevent: done\ndata: ${JSON.stringify(done.data)}\n\n`,
      { headers: { 'Content-Type': 'text/event-stream' } },
    )
    if (String(path).startsWith('/api/pages/')) return new Response('png', { headers: { 'Content-Type': 'image/png' } })
    return Response.json(source === 'история' ? [
      { role: 'agent', text: answer.sections.answer, answer, created_at: latest.checked_at },
    ] : [])
  })
  const { chat, getChatMessages, getPdfPage } = createMechanicApi(fetcher)
  openPage({ chat, getChatMessages, getPdfPage })
  if (source === 'поток') await ask('Есть ли такая операция в руководстве?')

  const badge = await screen.findByRole('button', { name: 'В руководстве нет ответа' })
  const hint = screen.getByText<HTMLParagraphElement>('В руководствах этой машины ответа не нашлось. Ниже — ближайшие разделы.')
  expect(hint.hidden).toBe(true)
  fireEvent.click(badge)
  expect(badge.getAttribute('aria-expanded')).toBe('true')
  expect(hint.hidden).toBe(false)
  fireEvent.click(badge)
  expect(hint.hidden).toBe(true)

  const nearest = screen.getByRole('heading', { name: nearestHeading }).parentElement!
  expect(within(nearest).getByText('Это не ответ на вопрос, а близкие разделы')).toBeTruthy()
  expect(within(nearest).getByText(nearestFragment.excerpt)).toBeTruthy()
  const chips = within(nearest).getAllByRole('button')
  expect(chips.map((chip) => chip.textContent)).toEqual([citationLabel, '236.01.01 РК, стр. 287', '236.01.01 РК, стр. 288'])

  fireEvent.click(chips[0])
  const dialog = await screen.findByRole('dialog', { name: citationLabel })
  expect(await within(dialog).findByRole('img', { name: `Страница руководства ${citationLabel}` })).toBeTruthy()
  fireEvent.click(within(dialog).getByRole('button', { name: `Текст фрагмента · ${citationLabel}` }))
  expect(within(dialog).getByText(nearestFragment.excerpt).tagName).toBe('MARK')
  expect(fetcher).toHaveBeenCalledWith(
    `/api/pages/yamz236_rk/286.png?${new URLSearchParams({ highlight: nearestFragment.excerpt })}`,
    expect.anything(),
  )
})

test('подтверждённый ответ показывает бейдж без блока ближайших разделов', async () => {
  openPage({ chat: chatEvents({ event: 'answer', data: { ...directAnswer, status: 'answered', nearest: [nearestFragment] } }) })
  await ask('Где найти проверку?')
  expect(await screen.findByRole('button', { name: 'Подтверждено руководством' })).toBeTruthy()
  expect(screen.queryByRole('heading', { name: nearestHeading })).toBeNull()
  expect(screen.queryByText(nearestFragment.excerpt)).toBeNull()
})

test('ответ о непригодной записи без цитат показывает бейдж по данным проверки', async () => {
  openPage({ chat: chatEvents({ event: 'answer', data: {
    kind: 'diagnostic', status: 'answered', sections: { answer: 'Повторите запись.' },
    citations: [], refusal_reason: null,
  } }) })
  await diagnose()
  const badge = await screen.findByRole('button', { name: 'По данным проверки' })
  expect(badge.getAttribute('aria-expanded')).toBe('false')
  expect(screen.queryByRole('button', { name: 'Подтверждено руководством' })).toBeNull()
  fireEvent.click(badge)
  const hint = screen.getByText<HTMLParagraphElement>('Ответ основан на результате проверки, ссылок на руководство в нём нет.')
  expect(hint.hidden).toBe(false)
})

test('пояснение not_found учитывает пустой список ближайших разделов', async () => {
  openPage({ chat: chatEvents({ event: 'answer', data: {
    ...directAnswer, status: 'not_found', nearest: [], citations: [], refusal_reason: 'low_relevance',
  } }) })
  await ask('Есть ли такая операция в руководстве?')

  fireEvent.click(await screen.findByRole('button', { name: 'В руководстве нет ответа' }))
  const hint = screen.getByText<HTMLParagraphElement>('В руководствах этой машины ответа не нашлось.')
  expect(hint.hidden).toBe(false)
  expect(screen.queryByRole('heading', { name: nearestHeading })).toBeNull()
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
  expect(within(dialog).queryByRole('button', { name: /Текст фрагмента/ })).toBeNull()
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

test('дословная выдержка из источника подписана исходной страницей и после перелистывания', async () => {
  const excerpt = 'Давление масла проверяют на прогретом двигателе.'
  const getPdfPage = vi.fn().mockResolvedValue({ image: new Blob(), highlightStatus: 'none' })
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:source-page')
    static revokeObjectURL = vi.fn()
  })
  openPage({
    chat: chatEvents({ event: 'answer', data: {
      ...directAnswer, citations: [{ ...citation, excerpt }, { ...citation, chunk_id: '2' }],
    } }),
    getPdfPage,
  })
  await diagnose()
  fireEvent.click(await screen.findByRole('button', { name: citationLabel }))
  const dialog = within(await screen.findByRole('dialog', { name: citationLabel }))
  fireEvent.click(dialog.getByRole('button', { name: `Текст фрагмента · ${citationLabel}` }))
  expect(dialog.getByText(excerpt).tagName).toBe('MARK')
  expect(getPdfPage).toHaveBeenNthCalledWith(1, expect.objectContaining({ highlight: excerpt }), expect.any(AbortSignal))

  fireEvent.click(dialog.getByRole('button', { name: 'стр. 287 ›' }))
  expect(await dialog.findByRole('img', { name: 'Страница руководства 236.01.01 РК, стр. 287' })).toBeTruthy()
  expect(dialog.queryByText(excerpt)).toBeNull()
  fireEvent.click(dialog.getByRole('button', { name: 'Текст фрагмента · 236.01.01 РК, выдержка со стр. 286' }))
  expect(dialog.getByText(excerpt).tagName).toBe('MARK')
  expect(getPdfPage).toHaveBeenNthCalledWith(2, expect.objectContaining({ highlight: undefined }), expect.any(AbortSignal))
})

test.each([404, 422])('листит PDF кнопками и свайпом, показывает плашку и границу (%s)', async (status) => {
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:page')
    static revokeObjectURL = vi.fn()
  })
  const fetcher = vi.fn(async (input: RequestInfo | URL) => {
    const path = input instanceof Request ? input.url : String(input)
    if (path.endsWith('/3.png')) return Response.json({}, { status })
    return new Response('png', { headers: { 'X-Highlight': path.includes('?') ? 'not_found' : 'none' } })
  })
  openPage({
    chat: chatEvents({ event: 'answer', data: { ...directAnswer, citations: [{ ...citation, pdf_page: 1 }] } }),
    getPdfPage: createMechanicApi(fetcher).getPdfPage,
  })
  await diagnose()
  const firstLabel = '236.01.01 РК, стр. 1'
  fireEvent.click(await screen.findByRole('button', { name: firstLabel }))
  const dialog = await screen.findByRole('dialog', { name: firstLabel })
  const view = within(dialog)
  const notice = 'Фраза для подсветки на этой странице не найдена.'
  expect(await view.findByText(notice)).toBeTruthy()
  expect(view.queryByRole('button', { name: '‹ стр. 0' })).toBeNull()
  expect(view.queryByRole('button', { name: /Текст фрагмента/ })).toBeNull()
  expect(view.queryByText('Проверка давления масла')).toBeNull()

  function swipe(element: HTMLElement, dx: number, dy: number) {
    fireEvent.touchStart(element, { touches: [{ clientX: 160, clientY: 120 }] })
    fireEvent.touchEnd(element, { changedTouches: [{ clientX: 160 + dx, clientY: 120 + dy }] })
  }

  fireEvent.click(view.getByRole('button', { name: 'стр. 2 ›' }))
  const secondLabel = 'Страница руководства 236.01.01 РК, стр. 2'
  swipe(await view.findByRole('img', { name: secondLabel }), 90, 5)
  expect(await view.findByText(notice)).toBeTruthy()
  swipe(view.getByRole('img', { name: `Страница руководства ${firstLabel}` }), -90, 5)
  expect(await view.findByRole('img', { name: secondLabel })).toBeTruthy()
  expect(view.queryByText(notice)).toBeNull()
  expect(fetcher.mock.calls.map(([path]) => path)).toEqual([
    `/api/pages/yamz236_rk/1.png?${new URLSearchParams({ highlight: 'Проверка давления масла' })}`,
    '/api/pages/yamz236_rk/2.png',
    `/api/pages/yamz236_rk/1.png?${new URLSearchParams({ highlight: 'Проверка давления масла' })}`,
    '/api/pages/yamz236_rk/2.png',
  ])

  fireEvent.click(view.getByRole('button', { name: 'стр. 3 ›' }))
  expect((await view.findByRole('alert')).textContent).toBe('Страница вне документа')
  expect(view.queryByRole('button', { name: 'стр. 4 ›' })).toBeNull()
  fireEvent.click(view.getByRole('button', { name: '‹ стр. 2' }))
  await view.findByRole('img', { name: secondLabel })
  swipe(view.getByRole('heading'), 5, 90)
  expect(screen.queryByRole('dialog')).toBeNull()
})

test('у каждого структурированного шага своя страница и дословная подсвеченная выдержка', async () => {
  const second = { ...citation, doc_id: 'manual-second', designation: 'Второе руководство', pdf_page: 19, chunk_id: '2' }
  const excerpts = ['Давление масла проверяют на прогретом двигателе.', 'Фильтр заменяют после осмотра.']
  const fetcher = vi.fn(async () => new Response('png', { headers: { 'Content-Type': 'image/png' } }))
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:cited-page')
    static revokeObjectURL = vi.fn()
  })
  openPage({
    chat: chatEvents({ event: 'answer', data: {
      kind: 'diagnostic', status: 'answered', refusal_reason: null, citations: [],
      sections: {
        checks: { steps: [
          { text: 'Измерьте давление.', citations: [{ ...citation, excerpt: excerpts[0] }] },
          { text: 'Осмотрите фильтр.', citations: [{ ...second, excerpt: excerpts[1] }] },
        ] },
        repair: 'Замените засорившийся фильтр.',
      },
    } }),
    getPdfPage: createMechanicApi(fetcher).getPdfPage,
  })
  await diagnose()
  expect(await screen.findByRole('button', { name: 'Подтверждено руководством' })).toBeTruthy()
  const checks = (await screen.findByRole('heading', { name: 'Проверки' })).parentElement!
  const [firstStep, secondStep] = Array.from(checks.querySelectorAll('ol > li'))
  expect(screen.getByText('Замените засорившийся фильтр.')).toBeTruthy()

  for (const [index, step, source] of [[0, firstStep, citation], [1, secondStep, second]] as const) {
    const label = `${source.designation}, стр. ${source.pdf_page}`
    const chips = within(step as HTMLElement).getAllByRole('button')
    expect(chips.map((chip) => chip.textContent)).toEqual([label])
    fireEvent.click(chips[0])
    const dialog = await screen.findByRole('dialog', { name: label })
    expect(await within(dialog).findByRole('img', { name: `Страница руководства ${label}` })).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: `Текст фрагмента · ${label}` }))
    expect(within(dialog).getByText(excerpts[index]).tagName).toBe('MARK')
    expect(fetcher).toHaveBeenNthCalledWith(index + 1,
      `/api/pages/${source.doc_id}/${source.pdf_page}.png?${new URLSearchParams({ highlight: excerpts[index] })}`,
      expect.anything(),
    )
    fireEvent.click(within(dialog).getByRole('button', { name: 'Закрыть' }))
  }
})

test.each(['поток', 'история'])('показывает текст и одну таблицу расхождения нормативов (%s)', async (source) => {
  const introduction = 'В руководствах приведены разные значения.'
  const recommendation = 'Отложите затяжку до проверки применимого значения.'
  const text = [
    introduction,
    '',
    '| Значение | Документ | Страница PDF | Условие |',
    '| --- | --- | --- | --- |',
    '| 421–461 кПа | Руководство А | 19 | Прогретый двигатель |',
    '| 500 кПа | Руководство Б | 286 | На стенде |',
    '',
    recommendation,
  ].join('\n')
  const answer: AgentAnswer = {
    ...directAnswer,
    status: 'conflict',
    sections: { answer: text },
    norms_conflict: [
      { value: '421–461', unit: 'кПа', designation: 'Руководство А', pdf_page: 19, condition: 'Прогретый двигатель' },
      { value: '500', unit: 'кПа', designation: 'Руководство Б', pdf_page: 286, condition: 'На стенде' },
    ],
  }
  if (source === 'поток') {
    openPage({ chat: chatEvents({ event: 'answer', data: answer }) })
    await ask('Момент затяжки крышек коренных подшипников?')
  } else {
    openPage({ getChatMessages: vi.fn().mockResolvedValue([
      { role: 'agent', text, answer, created_at: latest.checked_at },
    ]) })
  }

  const table = await screen.findByRole('table', { name: 'Расхождение нормативов' })
  const message = screen.getByRole('article', { name: 'Агент' })
  expect(within(message).getByText(introduction)).toBeTruthy()
  expect(within(message).getByText(recommendation)).toBeTruthy()
  expect(within(message).getAllByRole('table')).toEqual([table])
  expect(message.textContent).not.toContain('|')
  expect(within(table).getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual([
    'Значение', 'Документ', 'Страница', 'Условие',
  ])
  expect(within(table).getAllByRole('row').slice(1).map((row) =>
    within(row).getAllByRole('cell').map((cell) => cell.textContent),
  )).toEqual([
    ['421–461 кПа', 'Руководство А', '19', 'Прогретый двигатель'],
    ['500 кПа', 'Руководство Б', '286', 'На стенде'],
  ])
})

test('404 страницы PDF оставляет диалог открытым с понятной плашкой', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({ detail: 'PDF не загружен. Выполните make manuals.' }, { status: 404 }))
  openPage({ chat: chatEvents({ event: 'answer', data: directAnswer }), getPdfPage: createMechanicApi(fetcher).getPdfPage })
  await diagnose()
  fireEvent.click(await screen.findByRole('button', { name: citationLabel }))
  const dialog = await screen.findByRole('dialog', { name: citationLabel })
  expect((await within(dialog).findByRole('alert')).textContent).toBe('Руководство не загружено.')
})

test('C2 показывает в чате текст отказа сервера на вопрос о перегоне', async () => {
  const message = 'В руководстве нет разрешения на перегон в этих условиях. Зафиксируйте показания приборов на стоянке и проверьте условия буксировки по руководству.'
  const answer: AgentAnswer = {
    kind: 'direct',
    sections: { answer: message },
    citations: [],
    refusal_reason: 'insufficient_data',
  }
  const fetcher = vi.fn().mockResolvedValue(new Response(
    `event: answer\ndata: ${JSON.stringify(answer)}\n\nevent: done\ndata: ${JSON.stringify(done.data)}\n\n`,
    { headers: { 'Content-Type': 'text/event-stream' } },
  ))
  openPage({ chat: createMechanicApi(fetcher).chat })

  const question = 'Можно ли своим ходом?'
  const button = await screen.findByRole<HTMLButtonElement>('button', { name: question })
  await waitFor(() => expect(button.disabled).toBe(false))
  fireEvent.click(button)

  expect((await within(await screen.findByRole('article', { name: 'Агент' })).findByRole('status')).textContent).toBe(message)
  expect(fetcher).toHaveBeenCalledWith('/api/chat', expect.objectContaining({
    body: JSON.stringify({ vehicle_id: vehicle.vehicle_id, session_id: latest.session_id, message: question, draft_requested: false }),
  }))
})

test('контакт производителя открывает страницу PDF из отдельного блока ответа', async () => {
  const quote = 'Замечания принимаются по указанному в руководстве адресу.'
  const answer: AgentAnswer = {
    kind: 'direct', status: 'not_found', sections: { answer: 'В руководстве нет ответа.' },
    citations: [citation], refusal_reason: 'insufficient_data',
    manufacturer_contact: { organization: 'ОАО «Автодизель»', quote, citation },
  }
  const getPdfPage = vi.fn().mockRejectedValue(new ApiError(404, 'Руководство не загружено.'))
  openPage({ chat: chatEvents({ event: 'answer', data: answer }), getPdfPage })
  await ask('Как настроить передачу кодов?')

  const contact = within((await screen.findByRole('heading', { name: 'Контакт производителя' })).parentElement!)
  expect(contact.getByText(quote).tagName).toBe('BLOCKQUOTE')
  expect(screen.getAllByRole('button', { name: citationLabel })).toHaveLength(1)
  fireEvent.click(contact.getByRole('button', { name: citationLabel }))
  expect(await screen.findByRole('dialog', { name: citationLabel })).toBeTruthy()
  expect(getPdfPage).toHaveBeenCalledWith({
    citation: { doc_id: citation.doc_id, pdf_page: citation.pdf_page, designation: citation.designation },
    highlight: quote,
  }, expect.anything())
})

test.each(['поток', 'история'])('показывает наблюдения и причину отказа при отсутствии инструкции (%s)', async (source) => {
  const observations = 'Проверка S-0043: обнаружено отклонение F05.'
  const limitations = `${missingInstruction} Передайте результат проверки: отклонение F05 на двигателе ЯМЗ-236М2.`
  const answer: AgentAnswer = {
    kind: 'diagnostic', status: 'not_found', sections: { observations, limitations },
    citations: [], refusal_reason: 'insufficient_data',
  }
  if (source === 'поток') {
    openPage({ chat: chatEvents({ event: 'answer', data: answer }) })
    await ask('Подготовь черновик заявки.')
  } else {
    openPage({ getChatMessages: vi.fn().mockResolvedValue([
      { role: 'agent', text: limitations, answer, created_at: latest.checked_at },
    ]) })
  }

  const message = within(await screen.findByRole('article', { name: 'Агент' }))
  expect(message.getByRole('button', { name: 'В руководстве нет ответа' })).toBeTruthy()
  expect(message.getByRole('heading', { name: 'Наблюдения' })).toBeTruthy()
  expect(message.getByText(observations)).toBeTruthy()
  expect(message.getByRole('heading', { name: 'Ограничения' })).toBeTruthy()
  expect(message.getByText(limitations)).toBeTruthy()
  expect(message.queryByText(/Данных недостаточно/)).toBeNull()
})

test.each([{}, { answer: ' \n ' }])('показывает запасной отказ по руководству с моделью двигателя (%j)', async (sections) => {
  openPage({ chat: chatEvents({ event: 'answer', data: { ...directAnswer, citations: [], sections, refusal_reason: 'low_relevance' } }) })
  await ask('Есть ли такая операция в руководстве?')
  const banner = await within(screen.getByRole('article', { name: 'Агент' })).findByText(
    'В руководстве на ЯМЗ-236М2 нет ответа. Сфотографируйте маркировку узла и зафиксируйте наблюдаемый симптом.',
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

const partReference = { manual: '236.01.01 РК', doc_id: 'yamz236_rk', pdf_page: 231 }
const filter = {
  designation: '236-1012010-А3', name: 'Масляный фильтр', qty: 2,
  doc_id: partReference.doc_id, pdf_page: partReference.pdf_page, from_kit: true, selected: true, condition: null,
}
const filterPageLabel = `${partReference.manual}, стр. ${partReference.pdf_page}`
const draft: TicketDraft = {
  draft_id: 'draft-1',
  revision: 1,
  state: 'draft',
  recommended_urgency: 'high',
  urgency: 'high',
  urgency_reason: 'Низкое давление масла может повредить двигатель.',
  references_ui: [{ manual: citation.designation, pdf_page: citation.pdf_page, doc_id: 'manual-from-api' }, partReference],
  parts_ui: [filter],
  payload: {
    vehicle_id: vehicle.vehicle_id,
    session_id: latest.session_id,
    anomaly_type: 'F02',
    conclusion: 'Выявлено низкое давление масла.',
    urgency: 'high',
    operations: ['Заменить редукционный клапан масляного насоса при заедании плунжера, если промывки без разборки недостаточно.'],
    spare_parts: [filter.designation],
    references: [{ manual: citation.designation, pdf_page: citation.pdf_page }, { manual: partReference.manual, pdf_page: partReference.pdf_page }],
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

test('предлагает заново сформировать ремонтную заявку для устаревшего черновика', async () => {
  const obsolete = {
    ...draft, draft_id: 'm8-inspection', payload: { ...draft.payload, operations: ['Проверить давление масла'] },
  }
  const state = { ...emptyState, verdict, ticket_allowed: true, draft: obsolete, obsolete_draft_id: obsolete.draft_id }
  const getSessionState = vi.fn()
    .mockResolvedValueOnce(state)
    .mockResolvedValue({ ...state, obsolete_draft_id: null, draft })
  const chat = chatEvents({ event: 'ticket_draft', data: draft })
  const api = openPage({ getSessionState, chat })
  const action = await screen.findByRole<HTMLButtonElement>('button', { name: 'Сформировать заявку на ремонт' })
  expect(screen.queryByText('Проверить давление масла')).toBeNull()
  expect(screen.queryByRole('button', { name: confirmLabel })).toBeNull()
  await waitFor(() => expect(action.disabled).toBe(false))
  fireEvent.click(action)
  expect(api.chat).toHaveBeenCalledWith(
    expect.objectContaining({ message: 'Сформировать заявку на ремонт', draft_requested: true }),
    expect.any(AbortSignal),
  )
  expect(await screen.findByRole('button', { name: confirmLabel })).toBeTruthy()
})

test.each([
  ['unknown', 'Результат отправки неизвестен, проверьте в ТОиР'],
  ['created', 'Заявка TKT-0001 создана'],
  ['sending', 'Отправляю заявку в ТОиР…'],
] as const)('восстанавливает осмотр, вердикт и карточку %s после открытия и перезагрузки', async (state, status) => {
  const sessionId = 'S-0042'
  const path = `/mechanic/${vehicle.vehicle_id}?session_id=${sessionId}`
  const snapshot: SessionState = {
    verdict: { ...verdict, session_id: sessionId, color: 'yellow_preliminary', inspection_confirmed: true },
    injection_detected: true,
    inspection_confirmed: true,
    ticket_allowed: true,
    ticket_block_reason: null,
    draft: { ...draft, payload: { ...draft.payload, session_id: sessionId }, state, ticket_id: state === 'created' ? 'TKT-0001' : null },
  }
  const fetcher = vi.fn(async () => Response.json(snapshot))

  for (let open = 0; open < 2; open++) {
    const api = openPage({ getSessionState: createMechanicApi(fetcher).getSessionState }, path)
    const card = await screen.findByRole('region', { name: 'Карточка заявки' })
    expect(screen.getByRole<HTMLSelectElement>('combobox', { name: 'Проверка' }).value).toBe(sessionId)
    expect(screen.getByRole('heading', { name: 'Предварительно: модель не уверена' })).toBeTruthy()
    expect(screen.getByText('Дефект подтверждён осмотром.')).toBeTruthy()
    expect(screen.getByText(/В результатах диагностики обнаружена посторонняя команда/)).toBeTruthy()
    expect(within(card).getByText(status)).toBeTruthy()
    const part = within(card).getByRole<HTMLInputElement>('checkbox', { name: new RegExp(filter.designation) })
    expect(part.checked).toBe(true)
    expect(part.disabled).toBe(true)
    for (const name of [ticketLabel, inspectionLabel, confirmLabel]) {
      expect(screen.queryByRole('button', { name })).toBeNull()
    }
    expect(api.chat).not.toHaveBeenCalled()
    cleanup()
  }

  expect(fetcher).toHaveBeenCalledTimes(2)
  expect(fetcher).toHaveBeenLastCalledWith(`/api/vehicles/${vehicle.vehicle_id}/sessions/${sessionId}/state`,
    expect.objectContaining({ credentials: 'include', cache: 'no-store', signal: expect.any(AbortSignal) }),
  )
})

test('показывает сообщение о чужой проверке при 404 снимка', async () => {
  const message = 'Проверка не найдена для этой машины.'
  const api = openPage({ getSessionState: vi.fn().mockRejectedValue(new ApiError(404, message)) })
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', message)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: diagnosisLabel }).disabled).toBe(true)
  expect(api.chat).not.toHaveBeenCalled()
})

test('показывает черновик по текстовой просьбе и ждёт отдельного подтверждения', async () => {
  const api = openPage({
    chat: chatEvents(
      { event: 'verdict', data: verdict },
      { event: 'ticket_draft', data: draft },
    ),
  })
  const message = 'Подготовь черновик заявки'
  await ask(message)
  const card = await screen.findByRole('region', { name: 'Карточка заявки' })
  expect(within(card).getByText(draft.payload.conclusion)).toBeTruthy()
  expect(api.chat).toHaveBeenCalledExactlyOnceWith({
    vehicle_id: vehicle.vehicle_id, session_id: latest.session_id, message, draft_requested: false,
  }, expect.any(AbortSignal))
  expect(api.confirmTicketDraft).not.toHaveBeenCalled()
})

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

test('механик ищет предложения по детали заявки без действия принятия цены', async () => {
  const fetcher = vi.fn(async () => Response.json(marketOffersFixture(filter.designation)))
  const { api, card } = await reviewTicket({ getPartOffers: createMechanicApi(fetcher).getPartOffers })
  expect(fetcher).not.toHaveBeenCalled()
  const part = within(within(card).getByRole('checkbox', { name: new RegExp(filter.designation) }).closest('li')!)
  fireEvent.click(part.getByRole('button', { name: 'Где купить' }))
  expect(await part.findByText(pricedOffer.title)).toBeTruthy()
  expect(part.getAllByRole('link', { name: 'Открыть у продавца' })).toHaveLength(2)
  expect(part.getByText(/Найдено в интернете, не проверено/)).toBeTruthy()
  expect(part.queryByRole('button', { name: 'Принять как цену парка' })).toBeNull()
  expect(fetcher).toHaveBeenCalledExactlyOnceWith(`/api/parts/${encodeURIComponent(filter.designation)}/offers`,
    { credentials: 'include', signal: expect.any(AbortSignal) })
  expect(api.acceptPartOffer).not.toHaveBeenCalled()
  expect(api.updateTicketDraft).not.toHaveBeenCalled()
})

test('показывает черновик в чате и открывает указанную в нём страницу руководства', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({ detail: 'PDF не загружен.' }, { status: 404 }))
  const { api, card } = await reviewTicket({ getPdfPage: createMechanicApi(fetcher).getPdfPage })

  expect(api.chat).toHaveBeenLastCalledWith({
    vehicle_id: vehicle.vehicle_id, session_id: latest.session_id, message: ticketLabel, draft_requested: true,
  }, expect.any(AbortSignal))
  for (const text of [vehicle.vehicle_id, latest.session_id, 'F02 · Низкое давление масла', draft.payload.conclusion, filter.designation]) {
    expect(within(card).getByText(text)).toBeTruthy()
  }
  expect(within(card).getByText(/Низкое давление масла может повредить двигатель/)).toBeTruthy()
  expect(within(card).getByRole('heading', { name: 'Заявка на ремонт' })).toBeTruthy()
  expect(within(card).getByRole('heading', { name: 'Ремонтные работы' })).toBeTruthy()
  expect(Array.from(card.querySelectorAll('ol li'), (item) => item.textContent)).toEqual(draft.payload.operations)

  fireEvent.click(within(card).getByRole('button', { name: citationLabel }))
  const dialog = await screen.findByRole('dialog', { name: citationLabel })
  await within(dialog).findByRole('alert')
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/pages/manual-from-api/286.png', expect.anything())
})

test('показывает условие установки и отправляет PATCH при выборе детали без предвыбора', async () => {
  const part = {
    ...filter, designation: '2381.1701040', name: 'Крышка КПП',
    selected: false, condition: 'Для модернизированной коробки передач',
  }
  const ticket = { ...draft, parts_ui: [filter, part] }
  const fetcher = vi.fn().mockResolvedValue(Response.json({
    ...ticket, revision: 2, parts_ui: [filter, { ...part, selected: true }],
    payload: { ...ticket.payload, spare_parts: [filter.designation, part.designation] },
  }))
  const { card } = await reviewTicket({ updateTicketDraft: createMechanicApi(fetcher).updateTicketDraft }, ticket)
  const parts = within(within(card).getByRole('region', { name: 'Запчасти по руководству' }))
  const check = parts.getByRole<HTMLInputElement>('checkbox', { name: /Крышка КПП/ })
  expect(parts.getByText('Отметьте детали, подходящие к исполнению узла на этой машине')).toBeTruthy()
  expect(within(check.closest('li')!).getByText('Условие: Для модернизированной коробки передач')).toBeTruthy()
  expect(check.checked).toBe(false)
  expect(parts.getByRole<HTMLInputElement>('checkbox', { name: /Масляный фильтр/ }).checked).toBe(true)
  await waitFor(() => expect(check.disabled).toBe(false))

  fireEvent.click(check)
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets/drafts/draft-1', expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ revision: 1, spare_parts: [filter.designation, part.designation] }),
  }))
  await waitFor(() => expect(check.disabled).toBe(false))
  expect(check.checked).toBe(true)
})

test('сохраняет снятие и возврат детали через PATCH с актуальной ревизией', async () => {
  let finishUpdate!: (result: Response) => void
  const updating = new Promise<Response>((resolve) => { finishUpdate = resolve })
  const fetcher = vi.fn().mockReturnValueOnce(updating).mockResolvedValueOnce(Response.json({ ...draft, revision: 3 }))
  const getPdfPage = vi.fn().mockRejectedValue(new ApiError(404, 'PDF не загружен.'))
  const { card, api } = await reviewTicket({ updateTicketDraft: createMechanicApi(fetcher).updateTicketDraft, getPdfPage })
  const parts = within(within(card).getByRole('region', { name: 'Запчасти по руководству' }))
  const check = parts.getByRole<HTMLInputElement>('checkbox', { name: new RegExp(filter.designation) })
  const send = within(card).getByRole<HTMLButtonElement>('button', { name: confirmLabel })
  const sources = within(within(card).getByRole('list', { name: 'Источники заявки' }))
  expect(parts.getByText(filter.name)).toBeTruthy()
  expect(parts.getByText('× 2')).toBeTruthy()
  expect(parts.getByText('по руководству для этого кода')).toBeTruthy()
  expect(parts.getByText('Снимите лишние детали до подтверждения заявки. В ТОиР уйдут только отмеченные обозначения.')).toBeTruthy()
  expect(check.checked).toBe(true)
  await waitFor(() => expect(check.disabled).toBe(false))

  fireEvent.click(check)
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets/drafts/draft-1', expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ revision: 1, spare_parts: [] }),
  }))
  expect(check.checked).toBe(false)
  expect(check.disabled).toBe(true)
  expect(send.disabled).toBe(true)
  expect(within(card).getAllByRole<HTMLInputElement>('radio').every((radio) => radio.disabled)).toBe(true)
  fireEvent.click(send)
  expect(api.confirmTicketDraft).not.toHaveBeenCalled()
  finishUpdate(Response.json({
    ...draft, revision: 2, parts_ui: [{ ...filter, selected: false }], references_ui: draft.references_ui.slice(0, 1),
    payload: { ...draft.payload, spare_parts: [], references: draft.payload.references.slice(0, 1) },
  }))

  await waitFor(() => expect(check.disabled).toBe(false))
  expect(check.checked).toBe(false)
  expect(sources.queryByRole('button', { name: filterPageLabel })).toBeNull()
  fireEvent.click(parts.getByRole('button', { name: filterPageLabel }))
  const dialog = await screen.findByRole('dialog', { name: filterPageLabel })
  await within(dialog).findByRole('alert')
  expect(within(dialog).queryByRole('button', { name: /Текст фрагмента/ })).toBeNull()
  expect(getPdfPage).toHaveBeenCalledExactlyOnceWith({
    citation: { doc_id: filter.doc_id, pdf_page: filter.pdf_page, designation: partReference.manual },
    highlight: filter.designation,
  }, expect.any(AbortSignal))
  fireEvent.click(within(dialog).getByRole('button', { name: 'Закрыть' }))

  fireEvent.click(check)
  expect(fetcher).toHaveBeenNthCalledWith(2, '/api/tickets/drafts/draft-1', expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ revision: 2, spare_parts: [filter.designation] }),
  }))
  await waitFor(() => expect(check.disabled).toBe(false))
  expect(check.checked).toBe(true)
  expect(sources.getByRole('button', { name: filterPageLabel })).toBeTruthy()
})

test.each([
  [409, 'Черновик заявки изменился или уже подтверждён. Обновите страницу.'],
  [422, 'В черновике нет одной из выбранных деталей. Обновите страницу.'],
])('при ошибке PATCH %s показывает сообщение и возвращает галочку', async (status, message) => {
  let finishUpdate!: (result: Response) => void
  const fetcher = vi.fn().mockReturnValue(new Promise<Response>((resolve) => { finishUpdate = resolve }))
  const { card } = await reviewTicket({ updateTicketDraft: createMechanicApi(fetcher).updateTicketDraft })
  const check = within(card).getByRole<HTMLInputElement>('checkbox', { name: new RegExp(filter.designation) })
  await waitFor(() => expect(check.disabled).toBe(false))
  fireEvent.click(check)
  expect(check.checked).toBe(false)
  expect(check.disabled).toBe(true)

  finishUpdate(Response.json({ detail: [] }, { status }))
  expect((await within(card).findByRole('alert')).textContent).toBe(message)
  expect(check.checked).toBe(true)
  expect(check.disabled).toBe(false)
  expect(fetcher).toHaveBeenCalledTimes(1)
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
  expect(await within(chat).findByText('Заявка TKT-0001 создана')).toBeTruthy()
  expect(screen.queryByRole('button', { name: confirmLabel })).toBeNull()
  fireEvent.click(screen.getByRole('tab', { name: 'История машины' }))
  const history = screen.getByRole('tabpanel', { name: 'История машины' })
  expect(await within(history).findByText('TKT-0001')).toBeTruthy()
  await waitFor(() => expect(stored).toHaveBeenCalledTimes(2))
  expect(fetcher).toHaveBeenCalledTimes(1)
})

test('показывает номер ранее созданной заявки из истории по выбранной проверке', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json([storedTicket]))
  openPage({ listTickets: createMechanicApi(fetcher).listTickets })
  const chat = await screen.findByRole('region', { name: 'Чат с агентом' })
  expect(await within(chat).findByText('Заявка TKT-0001 создана')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets?vehicle_id=T792HO98', expect.objectContaining({
    credentials: 'include', signal: expect.any(AbortSignal),
  }))

  fireEvent.change(screen.getByRole('combobox', { name: 'Проверка' }), { target: { value: 'S-0042' } })
  expect(within(screen.getByRole('region', { name: 'Чат с агентом' })).queryByText('Заявка TKT-0001 создана')).toBeNull()
  fireEvent.click(screen.getByRole('tab', { name: 'История машины' }))
  const history = screen.getByRole('tabpanel', { name: 'История машины' })
  expect(await within(history).findByText('TKT-0001')).toBeTruthy()
})

test('смена срочности сохраняет новую ревизию и ждёт отдельного подтверждения', async () => {
  let finishUpdate!: (result: Response) => void
  const updating = new Promise<Response>((resolve) => { finishUpdate = resolve })
  const fetcher = vi.fn().mockReturnValueOnce(updating).mockResolvedValueOnce(Response.json({ ...created, revision: 2 }))
  const api = createMechanicApi(fetcher)
  const { card } = await reviewTicket({ updateTicketDraft: api.updateTicketDraft, confirmTicketDraft: api.confirmTicketDraft }, {
    ...draft, parts_ui: [], payload: { ...draft.payload, spare_parts: [] },
  })

  const urgency = within(within(card).getByRole('group', { name: 'Срочность' }))
  const medium = urgency.getByRole<HTMLInputElement>('radio', { name: 'Средняя' })
  const high = urgency.getByRole<HTMLInputElement>('radio', { name: 'Высокая' })
  const send = within(card).getByRole<HTMLButtonElement>('button', { name: confirmLabel })
  expect(urgency.getAllByRole<HTMLInputElement>('radio').map(({ value }) => value)).toEqual(['low', 'medium', 'high'])
  expect(urgency.getByText('Дефектовка до выпуска в рейс')).toBeTruthy()
  expect(within(high.closest('label')!).getByText('Рекомендована')).toBeTruthy()
  expect(within(card).getByText('По руководству не требуются / уточнить при дефектовке')).toBeTruthy()
  fireEvent.click(medium)
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets/drafts/draft-1', expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ revision: 1, urgency_override: 'medium' }),
  }))
  expect(send.disabled).toBe(true)
  fireEvent.click(send)
  finishUpdate(Response.json({ ...draft, revision: 2, urgency: 'medium', parts_ui: [], payload: { ...draft.payload, urgency: 'medium', spare_parts: [] } }))

  await within(card).findByText('Срочность изменена. Проверьте и подтвердите заявку.')
  expect(medium.checked).toBe(true)
  expect(urgency.getByText('Дефектовка на ближайшем ТО, машина работает под наблюдением')).toBeTruthy()
  expect(urgency.queryByText('Дефектовка до выпуска в рейс')).toBeNull()
  expect(within(high.closest('label')!).getByText('Рекомендована')).toBeTruthy()
  expect(within(medium.closest('label')!).queryByText('Рекомендована')).toBeNull()
  expect(send.disabled).toBe(false)
  expect(fetcher).toHaveBeenCalledTimes(1)
  fireEvent.click(send)
  expect(fetcher).toHaveBeenNthCalledWith(2, '/api/tickets/drafts/draft-1/confirm', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ revision: 2 }),
  }))
  expect(await screen.findByText('Заявка TKT-0001 создана')).toBeTruthy()
  expect(within(card).getByText('ПРИНЯТО ТОиР')).toBeTruthy()
})

test('поясняет выбранную низкую срочность', async () => {
  const { card } = await reviewTicket({}, { ...draft, urgency: 'low', payload: { ...draft.payload, urgency: 'low' } })
  const urgency = within(within(card).getByRole('group', { name: 'Срочность' }))

  expect(urgency.getByRole<HTMLInputElement>('radio', { name: 'Низкая' }).checked).toBe(true)
  expect(urgency.getByText('Узел проверяется на следующей проверке')).toBeTruthy()
})

test('после failed показывает ошибку и требует подготовить и подтвердить новую ревизию', async () => {
  const confirmTicketDraft = vi.fn()
    .mockResolvedValueOnce({ ...created, state: 'failed', ticket_id: null, message: 'ТОиР временно недоступен.' })
    .mockResolvedValueOnce({ ...created, revision: 2 })
  const updateTicketDraft = vi.fn().mockResolvedValue({ ...draft, revision: 2 })
  const { card } = await reviewTicket({ confirmTicketDraft, updateTicketDraft })
  const part = within(card).getByRole<HTMLInputElement>('checkbox', { name: new RegExp(filter.designation) })
  fireEvent.click(within(card).getByRole('button', { name: confirmLabel }))
  expect((await within(card).findByRole('alert')).textContent).toBe('ТОиР временно недоступен.')
  expect(within(card).queryByRole('button', { name: confirmLabel })).toBeNull()
  expect(part.disabled).toBe(true)

  fireEvent.click(within(card).getByRole('button', { name: 'Подготовить к повторной отправке' }))
  expect(updateTicketDraft).toHaveBeenCalledExactlyOnceWith('draft-1', { revision: 1, urgency_override: null })
  const send = await within(card).findByRole('button', { name: confirmLabel })
  expect(part.disabled).toBe(false)
  expect(confirmTicketDraft).toHaveBeenCalledTimes(1)
  fireEvent.click(send)
  expect(confirmTicketDraft).toHaveBeenNthCalledWith(2, 'draft-1', { revision: 2 })
  expect(await screen.findByText('Заявка TKT-0001 создана')).toBeTruthy()
})

test('502 при перепроверке оставляет черновик для отдельного подтверждения', async () => {
  const fetcher = vi.fn(async () => Response.json({ detail: 'Сервис диагностики недоступен.' }, { status: 502 }))
  const { api, card } = await reviewTicket({ confirmTicketDraft: createMechanicApi(fetcher).confirmTicketDraft })
  fireEvent.click(within(card).getByRole('button', { name: confirmLabel }))
  expect((await within(card).findByRole('alert')).textContent).toContain('Заявка не отправлена')
  expect(within(card).queryByText(/Результат отправки неизвестен/)).toBeNull()
  expect(within(card).getByRole<HTMLButtonElement>('button', { name: confirmLabel }).disabled).toBe(false)
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(api.getSessionState).toHaveBeenLastCalledWith({ vehicle_id: vehicle.vehicle_id, session_id: latest.session_id })
  expect(vi.mocked(api.getSessionState).mock.invocationCallOrder.at(-1)).toBeGreaterThan(fetcher.mock.invocationCallOrder[0])
})

test('422 при подтверждении заявки показывает причину отказа сервера', async () => {
  const detail = `${missingInstruction} Передайте результат проверки: отклонение F02 на двигателе ЯМЗ-236М2.`
  const fetcher = vi.fn(async () => Response.json({ detail }, { status: 422 }))
  const { card } = await reviewTicket({ confirmTicketDraft: createMechanicApi(fetcher).confirmTicketDraft })
  fireEvent.click(within(card).getByRole('button', { name: confirmLabel }))

  expect((await within(card).findByRole('alert')).textContent).toBe(detail)
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/api/tickets/drafts/draft-1/confirm', expect.objectContaining({ method: 'POST' }))
})

test.each([new TypeError(), new ApiError(502, 'Bad Gateway')])('при потере ответа (%s) читает снимок и показывает созданную заявку без повторного POST', async (error) => {
  const snapshot: SessionState = { ...emptyState, verdict, ticket_allowed: true, draft }
  const getSessionState = vi.fn(async () => snapshot)
  const confirmTicketDraft = vi.fn(async () => {
    snapshot.draft = { ...draft, state: 'created', ticket_id: 'TKT-0001' }
    throw error
  })
  openPage({ getSessionState, confirmTicketDraft })
  const card = await screen.findByRole('region', { name: 'Карточка заявки' })
  fireEvent.click(within(card).getByRole('button', { name: confirmLabel }))

  expect(await within(card).findByText('Заявка TKT-0001 создана')).toBeTruthy()
  expect(getSessionState).toHaveBeenLastCalledWith({ vehicle_id: vehicle.vehicle_id, session_id: latest.session_id })
  expect(confirmTicketDraft).toHaveBeenCalledTimes(1)
  expect(within(card).queryByRole('button', { name: confirmLabel })).toBeNull()
})

test.each(['sending', 'unknown', 'failed', 'updated', 'missing', 'offline'] as const)(
  'при 502 ждёт снимок и показывает результат проверки (%s)', async (outcome) => {
    const initial: SessionState = { ...emptyState, verdict, ticket_allowed: true, draft }
    let finish!: (value: SessionState) => void
    let loseConnection!: (error: Error) => void
    const reconciliation = new Promise<SessionState>((resolve, reject) => { finish = resolve; loseConnection = reject })
    const confirmTicketDraft = vi.fn().mockRejectedValue(new ApiError(502, 'Bad Gateway'))
    const getSessionState = vi.fn().mockResolvedValueOnce(initial).mockReturnValueOnce(reconciliation)
    openPage({ getSessionState, confirmTicketDraft })
    const card = within(await screen.findByRole('region', { name: 'Карточка заявки' }))
    fireEvent.click(card.getByRole('button', { name: confirmLabel }))

    expect(await card.findByText('Уточняю статус заявки…')).toBeTruthy()
    expect(card.queryByRole('alert')).toBeNull()
    expect(card.getByRole<HTMLButtonElement>('button', { name: confirmLabel }).disabled).toBe(true)
    if (outcome === 'offline') {
      loseConnection(new TypeError())
    } else {
      const stored = outcome === 'updated' ? { ...draft, revision: 2 }
        : outcome === 'missing' ? null : { ...draft, state: outcome, message: 'Сервис вернул ошибку HTTP 400.' }
      finish({ ...initial, draft: stored })
    }

    if (outcome === 'sending') {
      expect(await card.findByText('Отправляю заявку в ТОиР…')).toBeTruthy()
      expect(card.queryByRole('alert')).toBeNull()
    } else if (outcome === 'failed') {
      expect(await card.findByText('Не удалось отправить заявку.')).toBeTruthy()
      expect(card.getByRole('button', { name: 'Подготовить к повторной отправке' })).toBeTruthy()
    } else {
      expect(await card.findByText('Результат отправки неизвестен, проверьте в ТОиР')).toBeTruthy()
    }
    expect(card.queryByText(/Заявка не отправлена/)).toBeNull()
    expect(card.queryByRole('button', { name: confirmLabel })).toBeNull()
    expect(confirmTicketDraft).toHaveBeenCalledOnce()
  },
)

test.each([
  ['ответ unknown', () => Promise.resolve({ ...created, state: 'unknown', ticket_id: null } satisfies TicketConfirmation)],
  ['обрыв соединения', () => Promise.reject(new TypeError())],
] as const)('при неизвестном результате (%s) блокирует повторную отправку', async (_case, confirm) => {
  const confirmTicketDraft = vi.fn(confirm)
  const { card } = await reviewTicket({ confirmTicketDraft })
  fireEvent.click(within(card).getByRole('button', { name: confirmLabel }))
  expect((await within(card).findByRole('alert')).textContent).toBe('Результат отправки неизвестен, проверьте в ТОиР')
  expect(within(card).queryByRole('button', { name: confirmLabel })).toBeNull()
  expect(within(card).getAllByRole<HTMLInputElement>('radio').every((radio) => radio.disabled)).toBe(true)

  const selection = screen.getByRole('combobox', { name: 'Проверка' })
  fireEvent.change(selection, { target: { value: 'S-0042' } })
  fireEvent.change(selection, { target: { value: 'S-0043' } })
  const reopened = await screen.findByRole('region', { name: 'Карточка заявки' })
  expect(within(reopened).getByText('Результат отправки неизвестен, проверьте в ТОиР')).toBeTruthy()
  expect(confirmTicketDraft).toHaveBeenCalledTimes(1)
})
