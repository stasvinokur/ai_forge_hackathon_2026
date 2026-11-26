import { ApiError } from '../../application/ports'
import type { MechanicApi } from '../../application/ports'
import type { SessionUser } from '../../domain/auth'
import type { components, paths } from './schema'
import { parseAgentEvents } from './sse'

type AuthUser = components['schemas']['AuthUser']
type LoginRequest = paths['/api/auth/login']['post']['requestBody']['content']['application/json']
type ConsentRequest = paths['/api/auth/consent']['post']['requestBody']['content']['application/json']
type SessionStateResponse = components['schemas']['SessionState']

function jsonRequest(body: object, method: 'POST' | 'PATCH' = 'POST'): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

async function readError(response: Response): Promise<ApiError> {
  const body: { detail?: unknown } | null = await response.json().catch(() => null)
  const detail = body?.detail
  return new ApiError(response.status, typeof detail === 'string' && detail !== 'consent_required' ? detail : undefined)
}

async function readUser(response: Response): Promise<SessionUser> {
  const user: AuthUser = await response.json()
  if (!user || typeof user.login !== 'string' || typeof user.consent_granted !== 'boolean' ||
    (user.role !== 'mechanic' && user.role !== 'chief')) {
    throw new Error('Сервер прислал некорректные данные пользователя.')
  }
  return { login: user.login, role: user.role, consentGranted: user.consent_granted }
}

export function createMechanicApi(fetcher: typeof fetch = fetch, onUnauthorized?: () => void): MechanicApi {
  async function request(path: string, options?: RequestInit): Promise<Response> {
    const response = await fetcher(path, { ...options, credentials: 'include' })
    if (response.status === 401 && path !== '/api/auth/login' && path !== '/api/auth/me' && !options?.signal?.aborted) {
      onUnauthorized?.()
    }
    if (!response.ok) throw await readError(response)
    return response
  }

  return {
    async login(credentials) {
      const body: LoginRequest = { login: credentials.login, password: credentials.password }
      return readUser(await request('/api/auth/login', jsonRequest(body)))
    },
    async getSession(signal) {
      try {
        return await readUser(await request('/api/auth/me', { signal }))
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
    async acceptConsent() {
      const body: ConsentRequest = { accepted: true }
      return readUser(await request('/api/auth/consent', jsonRequest(body)))
    },
    async logout() {
      await request('/api/auth/logout', { method: 'POST' })
    },
    async listVehicles(signal) {
      return (await request('/api/vehicles', { signal })).json()
    },
    async getVehicle(vehicleId, signal) {
      return (await request(`/api/vehicles/${encodeURIComponent(vehicleId)}`, { signal })).json()
    },
    async getSessionState({ vehicle_id, session_id }, signal) {
      const path = `/api/vehicles/${encodeURIComponent(vehicle_id)}/sessions/${encodeURIComponent(session_id)}/state`
      const state: SessionStateResponse = await (await request(path, { signal, cache: 'no-store' })).json()
      return state
    },
    async getVehicleHistory(vehicleId, signal) {
      return (await request(`/api/vehicles/${encodeURIComponent(vehicleId)}/history`, { signal })).json()
    },
    async getFleet(engineModel, signal) {
      const query = engineModel ? `?${new URLSearchParams({ engine_model: engineModel })}` : ''
      return (await request(`/api/fleet${query}`, { signal })).json()
    },
    async listAudit({ vehicle_id, event, offset, limit }, signal) {
      const query = new URLSearchParams({ offset: String(offset), limit: String(limit) })
      if (vehicle_id) query.set('vehicle_id', vehicle_id)
      if (event) query.set('event', event)
      return (await request(`/api/audit?${query}`, { signal })).json()
    },
    async getChatMessages({ vehicle_id, session_id }, signal) {
      const query = new URLSearchParams({ session_id })
      return (await request(`/api/chat/${encodeURIComponent(vehicle_id)}/messages?${query}`, { signal })).json()
    },
    async getPdfPage({ citation, highlight }, signal) {
      const query = highlight ? `?${new URLSearchParams({ highlight })}` : ''
      const page = `/api/pages/${encodeURIComponent(citation.doc_id)}/${citation.pdf_page}.png`
      return (await request(page + query, { signal })).blob()
    },
    async confirmInspection(body, signal) {
      return (await request('/api/inspection/confirm', { ...jsonRequest(body), signal })).json()
    },
    async listTickets(vehicleId, signal) {
      const query = new URLSearchParams({ vehicle_id: vehicleId })
      return (await request(`/api/tickets?${query}`, { signal })).json()
    },
    async updateTicketDraft(draftId, body) {
      return (await request(`/api/tickets/drafts/${encodeURIComponent(draftId)}`, jsonRequest(body, 'PATCH'))).json()
    },
    async confirmTicketDraft(draftId, body) {
      return (await request(`/api/tickets/drafts/${encodeURIComponent(draftId)}/confirm`, jsonRequest(body))).json()
    },
    async *chat(body, signal) {
      const options = jsonRequest(body)
      const headers = new Headers(options.headers)
      headers.set('Accept', 'text/event-stream')
      const response = await request('/api/chat', { ...options, headers, signal })
      const contentType = response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase()
      if (contentType !== 'text/event-stream' || !response.body) {
        await response.body?.cancel().catch(() => undefined)
        throw new Error('Сервер не открыл поток чата.')
      }
      for await (const event of parseAgentEvents(response.body)) {
        yield event
        if (event.event === 'done') return
      }
      throw new Error('Поток чата прервался до завершения ответа.')
    },
  }
}
