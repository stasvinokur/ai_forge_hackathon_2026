import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ApiError } from '../application/ports'
import type { MechanicApi } from '../application/ports'
import type { SessionUser } from '../domain/auth'
import { App } from './App'

const mechanic = { login: 'mechanic', role: 'mechanic', consentGranted: true } as const
const chief = { login: 'chief', role: 'chief', consentGranted: true } as const
const admin = { login: 'admin', role: 'admin', consentGranted: true } as const

function openPage(path: string, user: SessionUser | null, overrides: Partial<MechanicApi> = {}) {
  window.history.replaceState(null, '', path)
  const api: MechanicApi = {
    getSession: vi.fn().mockResolvedValue(user),
    login: vi.fn().mockResolvedValue(mechanic),
    acceptConsent: vi.fn().mockResolvedValue(mechanic),
    logout: vi.fn().mockResolvedValue(undefined),
    recordPageview: vi.fn().mockResolvedValue(undefined),
    listAccessEvents: vi.fn().mockResolvedValue([]),
    listAccessVisits: vi.fn().mockResolvedValue([]),
    listAdminRequests: vi.fn().mockResolvedValue([]),
    getAdminRequest: vi.fn(),
    listAdminSignals: vi.fn().mockResolvedValue([]),
    resolveAdminSignal: vi.fn(),
    getAdminSummary: vi.fn(),
    listVehicles: vi.fn().mockResolvedValue([]),
    getVehicle: vi.fn(),
    getSessionState: vi.fn(),
    getVehicleHistory: vi.fn(),
    getVehicleResume: vi.fn().mockResolvedValue({ exchanges: [], open_drafts: [], tickets: [] }),
    getFleet: vi.fn().mockResolvedValue({ counts: { normal: 0, attention: 0, quarantine: 0, in_repair: 0 }, vehicles: [] }),
    getCosts: vi.fn().mockRejectedValue(new Error('Затраты недоступны')),
    setFleetPrice: vi.fn(),
    deleteFleetPrice: vi.fn(),
    getPartOffers: vi.fn(),
    acceptPartOffer: vi.fn(),
    getNmckCsv: vi.fn(),
    listAudit: vi.fn().mockResolvedValue([]),
    chat: vi.fn(),
    getChatMessages: vi.fn().mockResolvedValue([]),
    getPdfPage: vi.fn(),
    confirmInspection: vi.fn(),
    listTickets: vi.fn().mockResolvedValue([]),
    updateTicketDraft: vi.fn(),
    confirmTicketDraft: vi.fn(),
    ...overrides,
  }
  render(<App api={api} />)
  return api
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test.each([
  ['/fleet', mechanic, '/mechanic', 'Рабочее место механика'],
  ['/fleet/O263CH47', mechanic, '/mechanic', 'Рабочее место механика'],
  ['/fleet/audit', mechanic, '/mechanic', 'Рабочее место механика'],
  ['/fleet/costs', mechanic, '/mechanic', 'Рабочее место механика'],
  ['/admin', mechanic, '/mechanic', 'Рабочее место механика'],
  ['/admin/requests/17', chief, '/fleet', 'Парк техники'],
  ['/admin/summary', null, '/login', 'Вход в систему'],
  ['/admin', { ...admin, consentGranted: false }, '/consent', 'Согласие на обработку персональных данных'],
  ['/login', admin, '/admin', 'Администрирование'],
  ['/mechanic/T792HO98', admin, '/admin', 'Администрирование'],
  ['/fleet', admin, '/admin', 'Администрирование'],
  ['/mechanic', chief, '/fleet', 'Парк техники'],
  ['/', chief, '/fleet', 'Парк техники'],
  ['/consent', mechanic, '/mechanic', 'Рабочее место механика'],
  ['/login', chief, '/fleet', 'Парк техники'],
  ['/mechanic', null, '/login', 'Вход в систему'],
  ['/fleet', { ...mechanic, consentGranted: false }, '/consent', 'Согласие на обработку персональных данных'],
] as const)('AuthGuard открывает %s для %j по маршруту %s', async (path, user, destination, title) => {
  const api = openPage(path, user)

  expect(await screen.findByRole('heading', { name: title })).toBeTruthy()
  expect(window.location.pathname).toBe(destination)
  if (user?.role !== 'admin') {
    expect(api.listAdminSignals).not.toHaveBeenCalled()
    expect(api.getAdminRequest).not.toHaveBeenCalled()
    expect(api.getAdminSummary).not.toHaveBeenCalled()
  }
  if (user?.role === 'mechanic') {
    expect(api.getFleet).not.toHaveBeenCalled()
    expect(api.getCosts).not.toHaveBeenCalled()
    expect(api.getVehicleHistory).not.toHaveBeenCalled()
    expect(api.listAudit).not.toHaveBeenCalled()
  }
})

test('401 рабочего API сбрасывает сохранённую сессию и открывает вход', async () => {
  window.history.replaceState(null, '', '/mechanic')
  const fetcher = vi.fn(async (path: RequestInfo | URL) => path === '/api/auth/me'
    ? Response.json({ login: mechanic.login, role: mechanic.role, consent_granted: true })
    : Response.json({ detail: 'Требуется вход.' }, { status: 401 }))
  vi.stubGlobal('fetch', fetcher)

  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Вход в систему' })).toBeTruthy()
  expect(window.location.pathname).toBe('/login')
  expect(fetcher.mock.calls.map(([path]) => path).filter((path) => path !== '/api/audit/pageview'))
    .toEqual(['/api/auth/me', '/api/vehicles'])
})

test.each([
  [new ApiError(401), 'Неверный логин или пароль.'],
  [new ApiError(429), 'Слишком много попыток входа. Попробуйте позже.'],
  [new TypeError(), 'Не удалось войти. Попробуйте ещё раз.'],
])('LoginPage обрабатывает отклонённый Promise и показывает %s', async (error, message) => {
  const api = openPage('/', null, { login: vi.fn().mockRejectedValue(error) })

  await screen.findByRole('heading', { name: 'Вход в систему' })
  fireEvent.change(screen.getByLabelText('Логин'), { target: { value: 'mechanic' } })
  fireEvent.change(screen.getByLabelText('Пароль'), { target: { value: crypto.randomUUID() } })
  fireEvent.click(screen.getByRole('button', { name: 'Войти' }))

  expect((await screen.findByRole('alert')).textContent).toBe(message)
  expect(api.login).toHaveBeenCalledTimes(1)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Войти' }).disabled).toBe(false)
  expect(window.location.pathname).toBe('/login')
})

test('требует явное согласие и возвращает на вход после выхода', async () => {
  const api = openPage('/mechanic', { ...mechanic, consentGranted: false })
  const submit = await screen.findByRole<HTMLButtonElement>('button', { name: 'Подтвердить согласие' })
  expect(submit.disabled).toBe(true)
  fireEvent.submit(submit.form!)
  expect(api.acceptConsent).not.toHaveBeenCalled()

  fireEvent.click(screen.getByRole('checkbox', { name: 'Согласен на обработку персональных данных' }))
  fireEvent.click(submit)

  expect(await screen.findByRole('heading', { name: 'Рабочее место механика' })).toBeTruthy()
  expect(api.acceptConsent).toHaveBeenCalledTimes(1)
  expect(screen.getByText('Механик', { exact: true })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Выйти' }))

  expect(await screen.findByRole('heading', { name: 'Вход в систему' })).toBeTruthy()
  expect(api.logout).toHaveBeenCalledTimes(1)
})

test('показывает ошибки проверки сессии и повторного запроса', async () => {
  const api = openPage('/fleet', null, { getSession: vi.fn().mockRejectedValue(new TypeError()) })

  const retry = await screen.findByRole('button', { name: 'Повторить' })
  fireEvent.click(retry)

  expect((await screen.findByRole('alert')).textContent).toBe('Не удалось проверить вход. Попробуйте ещё раз.')
  expect(api.getSession).toHaveBeenCalledTimes(2)
  expect(screen.queryByRole('heading', { name: 'Парк техники' })).toBeNull()
})

test('показывает ошибку выхода и сохраняет рабочий экран', async () => {
  openPage('/fleet', chief, { logout: vi.fn().mockRejectedValue(new TypeError()) })

  await screen.findByRole('heading', { name: 'Парк техники' })
  fireEvent.click(screen.getByRole('button', { name: 'Выйти' }))

  expect((await screen.findByRole('alert')).textContent).toBe('Не удалось выйти. Попробуйте ещё раз.')
  expect(window.location.pathname).toBe('/fleet')
})

test('обрабатывает отказ при сохранении согласия и блокирует выход до ответа', async () => {
  let rejectConsent!: (reason: unknown) => void
  const pendingConsent = new Promise<SessionUser>((_, reject) => {
    rejectConsent = reject
  })
  const api = openPage('/consent', { ...mechanic, consentGranted: false }, {
    acceptConsent: vi.fn().mockReturnValue(pendingConsent),
  })
  const consent = await screen.findByRole('checkbox', { name: 'Согласен на обработку персональных данных' })
  fireEvent.click(consent)
  fireEvent.click(screen.getByRole('button', { name: 'Подтвердить согласие' }))

  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Выйти' }).disabled).toBe(true)
  expect(api.logout).not.toHaveBeenCalled()
  rejectConsent(new TypeError())

  expect((await screen.findByRole('alert')).textContent).toBe('Не удалось сохранить согласие. Попробуйте ещё раз.')
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Подтвердить согласие' }).disabled).toBe(false)
})
