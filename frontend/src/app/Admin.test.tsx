import { focusManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { AuthProvider } from '../application/auth'
import type { AccessEvent, AccessVisit } from '../domain/access'
import type { AdminRequest, AdminRequestDetail, AdminSignal } from '../domain/admin'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { AuthGuard } from '../presentation/components/AuthGuard'
import { AdminRequestPage } from '../presentation/pages/admin/AdminRequestPage'
import { AdminRequestsPage } from '../presentation/pages/admin/AdminRequestsPage'
import { AdminSignalsPage } from '../presentation/pages/admin/AdminSignalsPage'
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
const visit: AccessVisit = {
  id: 36, login: 'guest', role: 'mechanic', ip: '192.0.2.10', browser: 'Chrome', os: 'Windows',
  first_at: '2026-11-27T11:36:00Z', last_at: '2026-11-27T11:52:03Z', event_count: 7,
  pages: ['/mechanic', '/mechanic/T792HO98'],
}
const accessEvent: AccessEvent = {
  id: 37, ts: visit.last_at, kind: 'page', login: visit.login, role: visit.role, method: 'POST',
  path: '/mechanic/T792HO98', route: '/api/audit/pageview', status: 204, duration_ms: 3, ip: visit.ip,
  user_agent: 'Chrome/130.0.0.0', session_hash: '0123456789abcdef',
}

function openAdmin(path: string) {
  let resolved: AdminSignal | undefined
  window.history.replaceState(null, '', path)
  const fetcher = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const url = new URL(String(input), window.location.origin)
    if (url.pathname === '/api/auth/me') return Response.json({ login: 'admin', role: 'admin', consent_granted: true })
    if (url.pathname === '/api/audit/pageview') throw new TypeError('Тест: сеть недоступна')
    if (url.pathname === '/api/admin/access') return Response.json([accessEvent])
    if (url.pathname === '/api/admin/access/visits') return Response.json([visit])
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

test('отправляет просмотр при смене экрана без query и hash, даже если первый запрос не удался', async () => {
  const fetcher = openAdmin('/admin?state=open#top')
  const pageviews = () => fetcher.mock.calls.filter(([url]) => url === '/api/audit/pageview')
  const link = await screen.findByRole('link', { name: 'Журнал запросов' })
  await waitFor(() => expect(pageviews()).toHaveLength(1))
  act(() => {
    window.history.pushState(null, '', '/admin?state=resolved#bottom')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  expect(pageviews()).toHaveLength(1)
  fireEvent.click(link)
  await screen.findByRole('heading', { name: 'Журнал запросов' })
  await waitFor(() => expect(pageviews()).toHaveLength(2))
  expect(pageviews().map(([, options]) => [options?.method, JSON.parse(String(options?.body))])).toEqual([
    ['POST', { path: '/admin' }],
    ['POST', { path: '/admin/requests' }],
  ])
})

test('вкладка «Посещения» показывает визиты, ленту и отправляет выбранные фильтры', async () => {
  const fetcher = openAdmin('/admin')
  fireEvent.click(await screen.findByRole('link', { name: 'Посещения' }))
  expect(window.location.pathname).toBe('/admin/access')
  const visits = within(await screen.findByRole('table', { name: 'Визиты' }))
  expect(visits.getByText('guest')).toBeTruthy()
  expect(visits.getByText('Chrome · Windows')).toBeTruthy()
  expect(visits.getByText('192.0.2.10')).toBeTruthy()
  expect(visits.getByText('/mechanic/T792HO98')).toBeTruthy()
  const events = within(await screen.findByRole('table', { name: 'События' }))
  expect(events.getByText('Просмотр экрана')).toBeTruthy()
  expect(events.getByRole('cell', { name: '/mechanic/T792HO98' })).toBeTruthy()
  expect(events.getByText(/^\d{2}\.\d{2} \d{2}:\d{2}:\d{2}$/)).toBeTruthy()

  const eventType = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Тип события' })
  expect(eventType.selectedOptions[0].textContent).toBe('Посещения (входы и экраны)')
  const requestsTo = (pathname: string) => fetcher.mock.calls
    .map(([path]) => new URL(String(path), window.location.origin))
    .filter((url) => url.pathname === pathname)
  const accessRequests = () => requestsTo('/api/admin/access')
  expect(accessRequests()[0].searchParams.getAll('kind')).toEqual(['login', 'login_failed', 'logout', 'page'])
  expect(requestsTo('/api/admin/access/visits')[0].searchParams.has('kind')).toBe(false)

  fireEvent.change(eventType, { target: { value: '' } })
  fireEvent.click(screen.getByRole('button', { name: 'Применить' }))
  await waitFor(() => expect(accessRequests().at(-1)?.searchParams.has('kind')).toBe(false))

  fireEvent.change(screen.getByLabelText('Логин'), { target: { value: 'guest' } })
  fireEvent.change(eventType, { target: { value: 'page' } })
  fireEvent.change(screen.getByLabelText('С даты'), { target: { value: '2026-11-27' } })
  fireEvent.change(screen.getByLabelText('По дату'), { target: { value: '2026-11-27' } })
  fireEvent.click(screen.getByRole('button', { name: 'Применить' }))
  await waitFor(() => {
    const url = accessRequests().at(-1)
    expect(Object.fromEntries(url?.searchParams ?? [])).toEqual({
      login: 'guest', kind: 'page', limit: '30', offset: '0',
      from: new Date('2026-11-27T00:00:00').toISOString(), to: new Date('2026-11-28T00:00:00').toISOString(),
    })
  })
})

const adminSession = { login: 'admin', role: 'admin', consent_granted: true }
const mechanicSession = { login: 'mechanic', role: 'mechanic', consent_granted: true }
const adminCache = { queryKey: ['admin'] }
const requestKey = ['admin', 'request', '17']
const sessionChangeKey = 'mechanic:auth-session'

function deferredResponse() {
  let resolve!: (response: Response) => void
  const promise = new Promise<Response>((complete) => { resolve = complete })
  return { promise, resolve }
}

function openAdminRoute(path: string, fetcher: typeof fetch) {
  const api = createMechanicApi(fetcher)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <AuthProvider api={api}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<AuthGuard access="admin" />}>
              <Route path="/admin" element={<AdminSignalsPage api={api} />} />
              <Route path="/admin/requests" element={<AdminRequestsPage api={api} />} />
              <Route path="/admin/requests/:id" element={<AdminRequestPage api={api} />} />
            </Route>
            <Route element={<AuthGuard access="mechanic" />}>
              <Route path="/mechanic" element={<h1>Рабочее место механика</h1>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  )
  return client
}

afterEach(() => {
  cleanup()
  focusManager.setFocused(undefined)
  vi.useRealTimers()
  window.localStorage.removeItem(sessionChangeKey)
})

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

test('статус 403 скрывает трейс и очищает админский кэш до чтения тела ошибки и ответа /me', async () => {
  const session = deferredResponse()
  const getSession = vi.fn().mockResolvedValueOnce(Response.json(adminSession)).mockReturnValue(session.promise)
  const getRequest = vi.fn().mockResolvedValueOnce(Response.json(detail))
    .mockImplementation(() => new Response(new ReadableStream(), { status: 403 }))
  const client = openAdminRoute('/admin/requests/17', (path) => path === '/api/auth/me' ? getSession() : getRequest())
  expect(await screen.findByText('Сохранённый ответ помощника.')).toBeTruthy()
  client.setQueryData(['admin', 'requests'], [row])

  void client.refetchQueries({ queryKey: requestKey })

  await waitFor(() => expect(screen.queryByText('Сохранённый ответ помощника.')).toBeNull())
  expect(client.getQueriesData(adminCache)).toEqual([])
  expect(getSession).toHaveBeenCalledTimes(2)
  session.resolve(Response.json(mechanicSession))
  expect(await screen.findByRole('heading', { name: 'Рабочее место механика' })).toBeTruthy()
})

test('смена сессии в другой вкладке скрывает данные и отменяет выполняющийся админский запрос', async () => {
  const session = deferredResponse()
  const request = deferredResponse()
  const getSession = vi.fn().mockResolvedValueOnce(Response.json(adminSession)).mockReturnValue(session.promise)
  const getRequest = vi.fn<(_: RequestInit | undefined) => Promise<Response>>()
    .mockResolvedValueOnce(Response.json(detail)).mockReturnValue(request.promise)
  const client = openAdminRoute('/admin/requests/17', (path, init) => path === '/api/auth/me' ? getSession() : getRequest(init))
  expect(await screen.findByText('Сохранённый ответ помощника.')).toBeTruthy()
  client.setQueryData(['admin', 'requests'], [row])
  void client.refetchQueries({ queryKey: requestKey })
  const oldRequest = getRequest.mock.lastCall?.[0]?.signal
  expect(oldRequest?.aborted).toBe(false)

  fireEvent(window, new StorageEvent('storage', { key: sessionChangeKey, newValue: 'session-changed' }))

  await waitFor(() => expect(screen.queryByText('Сохранённый ответ помощника.')).toBeNull())
  expect(oldRequest?.aborted).toBe(true)
  expect(client.getQueriesData(adminCache)).toEqual([])
  expect(getSession).toHaveBeenCalledTimes(2)
  request.resolve(Response.json(detail))
  session.resolve(Response.json(mechanicSession))
  expect(await screen.findByRole('heading', { name: 'Рабочее место механика' })).toBeTruthy()
  expect(client.getQueriesData(adminCache)).toEqual([])
})

test('при возврате фокуса проверяет роль и очищает админский кэш без события из другой вкладки', async () => {
  const getSession = vi.fn().mockResolvedValueOnce(Response.json(adminSession))
    .mockResolvedValueOnce(Response.json({ ...mechanicSession, login: adminSession.login }))
  const client = openAdminRoute('/admin/requests/17', async (path) => path === '/api/auth/me' ? getSession() : Response.json(detail))
  expect(await screen.findByText('Сохранённый ответ помощника.')).toBeTruthy()

  focusManager.setFocused(false)
  focusManager.setFocused(true)

  expect(await screen.findByRole('heading', { name: 'Рабочее место механика' })).toBeTruthy()
  expect(getSession).toHaveBeenCalledTimes(2)
  expect(client.getQueriesData(adminCache)).toEqual([])
})

test('403 при разборе сигнала удаляет данные и оставляет возможность повтора и выхода, если /me всё ещё возвращает админа', async () => {
  const getSignals = vi.fn(() => Response.json([openSignal]))
  const client = openAdminRoute('/admin', async (input) => {
    const { pathname } = new URL(String(input), window.location.origin)
    if (pathname === '/api/auth/me') return Response.json(adminSession)
    if (pathname === '/api/admin/signals') return getSignals()
    return Response.json({}, { status: 403 })
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Разобрано' }))
  fireEvent.click(screen.getByRole('button', { name: 'Сохранить отметку' }))

  expect((await screen.findByRole('alert')).textContent).toBe('Нет доступа к администрированию.')
  expect(screen.getByRole('button', { name: 'Выйти' })).toBeTruthy()
  expect(screen.queryByText(openSignal.question)).toBeNull()
  expect(client.getQueriesData(adminCache)).toEqual([])
  expect(client.getMutationCache().getAll()).toEqual([])
  expect(getSignals).toHaveBeenCalledTimes(1)

  fireEvent.click(screen.getByRole('button', { name: 'Повторить' }))
  expect(await screen.findByText(openSignal.question)).toBeTruthy()
  expect(getSignals).toHaveBeenCalledTimes(2)
})

test('успешные вход и выход отправляют разные уведомления о смене сессии', async () => {
  window.history.replaceState(null, '', '/login')
  const api = createMechanicApi(async (path) => {
    if (path === '/api/auth/login') return Response.json(adminSession)
    if (path === '/api/auth/logout') return new Response(null, { status: 204 })
    if (path === '/api/auth/me') return Response.json({}, { status: 401 })
    return Response.json([])
  })
  render(<App api={api} />)
  await screen.findByRole('heading', { name: 'Вход в систему' })
  fireEvent.change(screen.getByLabelText('Логин'), { target: { value: adminSession.login } })
  fireEvent.change(screen.getByLabelText('Пароль'), { target: { value: crypto.randomUUID() } })
  fireEvent.click(screen.getByRole('button', { name: 'Войти' }))

  await screen.findByRole('heading', { name: 'Администрирование' })
  const logout = screen.getByRole<HTMLButtonElement>('button', { name: 'Выйти' })
  expect(logout.disabled).toBe(false)
  const loginNotification = window.localStorage.getItem(sessionChangeKey)
  expect(loginNotification).toBeTruthy()
  fireEvent.click(logout)

  expect(await screen.findByRole('heading', { name: 'Вход в систему' })).toBeTruthy()
  const logoutNotification = window.localStorage.getItem(sessionChangeKey)
  expect(logoutNotification).toBeTruthy()
  expect(logoutNotification).not.toBe(loginNotification)
})

test.each([
  ['/admin', '/api/admin/signals', openSignal],
  ['/admin/requests', '/api/admin/requests', row],
] as const)('маршрут %s обновляется каждые 15 секунд и по фокусу, сохраняя видимые строки', async (path, endpoint, item) => {
  vi.useFakeTimers()
  focusManager.setFocused(true)
  const poll = deferredResponse()
  const onFocus = deferredResponse()
  const sessionOnFocus = deferredResponse()
  const getSession = vi.fn().mockResolvedValueOnce(Response.json(adminSession)).mockReturnValue(sessionOnFocus.promise)
  const getItems = vi.fn().mockResolvedValueOnce(Response.json([item]))
    .mockReturnValueOnce(poll.promise).mockReturnValueOnce(onFocus.promise)
  openAdminRoute(path, async (input) => {
    const { pathname } = new URL(String(input), window.location.origin)
    if (pathname === '/api/auth/me') return getSession()
    if (pathname === endpoint) return getItems()
    return Response.json({}, { status: 404 })
  })
  await act(() => vi.advanceTimersByTimeAsync(10))
  await act(() => vi.advanceTimersByTimeAsync(10))
  const initialRow = screen.getByText(item.question)

  await act(() => vi.advanceTimersByTimeAsync(15_000))

  expect(getItems).toHaveBeenCalledTimes(2)
  expect(screen.getByText(item.question)).toBe(initialRow)
  expect(screen.queryByRole('status')).toBeNull()
  const newItem = 'type' in item
    ? { ...item, id: '18:conflict', request_id: 18, type: 'conflict', question: 'Новый запрос' }
    : { ...item, id: 18, status: 'conflict', question: 'Новый запрос' }
  poll.resolve(Response.json([newItem, item]))
  await act(() => vi.advanceTimersByTimeAsync(10))
  expect(screen.getByText(newItem.question)).toBeTruthy()

  focusManager.setFocused(false)
  focusManager.setFocused(true)
  await act(() => vi.advanceTimersByTimeAsync(10))

  expect(getItems).toHaveBeenCalledTimes(3)
  expect(getSession).toHaveBeenCalledTimes(2)
  expect(screen.getByText(item.question)).toBe(initialRow)
  expect(screen.queryByRole('status')).toBeNull()
  const nextItem = { ...newItem, question: 'Запрос после возврата фокуса' }
  sessionOnFocus.resolve(Response.json(adminSession))
  onFocus.resolve(Response.json([nextItem, item]))
  await act(() => vi.advanceTimersByTimeAsync(10))
  expect(screen.getByText(nextItem.question)).toBeTruthy()
})
