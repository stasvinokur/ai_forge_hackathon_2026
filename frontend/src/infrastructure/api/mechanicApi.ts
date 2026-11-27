import { ApiError, PartOfferConflict } from '../../application/ports'
import type { MechanicApi } from '../../application/ports'
import type { SessionUser } from '../../domain/auth'
import type { components, paths } from './schema'
import { parseAgentEvents } from './sse'

type AuthUser = components['schemas']['AuthUser']
type LoginRequest = paths['/api/auth/login']['post']['requestBody']['content']['application/json']
type ConsentRequest = paths['/api/auth/consent']['post']['requestBody']['content']['application/json']
type PageviewRequest = paths['/api/audit/pageview']['post']['requestBody']['content']['application/json']
type SessionStateResponse = components['schemas']['SessionState']
type MarketOfferConflictResponse = components['schemas']['MarketOfferConflictResponse']

function jsonRequest(body: object, method: 'POST' | 'PATCH' | 'PUT' = 'POST'): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

async function readError(response: Response): Promise<ApiError> {
  const body: Partial<MarketOfferConflictResponse> | null = await response.json().catch(() => null)
  const detail = body?.detail
  const message = typeof detail === 'string' && detail !== 'consent_required' ? detail : undefined
  const currentPrice = body?.current_price_rub
  if (response.status === 409 && (currentPrice === null || typeof currentPrice === 'number')) {
    return new PartOfferConflict(currentPrice, message)
  }
  return new ApiError(response.status, message)
}

async function readUser(response: Response): Promise<SessionUser> {
  const user: AuthUser = await response.json()
  if (!user || typeof user.login !== 'string' || typeof user.consent_granted !== 'boolean' ||
    (user.role !== 'mechanic' && user.role !== 'chief' && user.role !== 'admin')) {
    throw new Error('Сервер прислал некорректные данные пользователя.')
  }
  return { login: user.login, role: user.role, consentGranted: user.consent_granted }
}

function queryString(filters: object): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (typeof item === 'string' || typeof item === 'number') query.append(key, String(item))
    }
  }
  return query.size ? `?${query}` : ''
}

export function createMechanicApi(fetcher: typeof fetch = fetch, onUnauthorized?: () => void): MechanicApi {
  async function request(path: string, options?: RequestInit): Promise<Response> {
    const response = await fetcher(path, { ...options, credentials: 'include' })
    if (response.status === 401 && path !== '/api/auth/login' && path !== '/api/auth/me' && !options?.signal?.aborted) {
      onUnauthorized?.()
    }
    if (response.status === 403 && path.startsWith('/api/admin/')) {
      void response.body?.cancel().catch(() => undefined)
      throw new ApiError(403)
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
    async recordPageview(path) {
      const body: PageviewRequest = { path }
      const response = await fetcher('/api/audit/pageview', {
        ...jsonRequest(body), credentials: 'include', keepalive: true,
      })
      await response.body?.cancel()
    },
    async listAccessEvents(filters, signal) {
      const events: components['schemas']['AccessEvent'][] = await (await request(`/api/admin/access${queryString(filters)}`, { signal })).json()
      return events
    },
    async listAccessVisits(filters, signal) {
      const visits: components['schemas']['AccessVisit'][] = await (await request(`/api/admin/access/visits${queryString(filters)}`, { signal })).json()
      return visits
    },
    async listAdminRequests(filters, signal) {
      const items: components['schemas']['RequestItem'][] = await (await request(`/api/admin/requests${queryString(filters)}`, { signal })).json()
      return items
    },
    async getAdminRequest(id, signal) {
      const detail: components['schemas']['RequestDetail'] = await (await request(`/api/admin/requests/${encodeURIComponent(id)}`, { signal })).json()
      return detail
    },
    async listAdminSignals(state, offset, limit, signal) {
      const signals: components['schemas']['AdminSignal'][] = await (await request(`/api/admin/signals${queryString({ state, offset, limit })}`, { signal })).json()
      return signals
    },
    async resolveAdminSignal(id, note) {
      const resolution: components['schemas']['SignalResolution'] = await (await request(
        `/api/admin/signals/${encodeURIComponent(id)}/resolve`, jsonRequest({ note }),
      )).json()
      return resolution
    },
    async getAdminSummary(period, signal) {
      const summary: components['schemas']['AdminSummary'] = await (await request(`/api/admin/summary${queryString(period)}`, { signal })).json()
      return summary
    },
    async listVehicles(signal) {
      const vehicles: components['schemas']['VehicleListItem'][] = await (await request('/api/vehicles', { signal })).json()
      return vehicles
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
    async getVehicleResume(vehicleId, signal) {
      const resume: components['schemas']['VehicleResume'] = await (await request(
        `/api/vehicles/${encodeURIComponent(vehicleId)}/resume`, { signal, cache: 'no-store' },
      )).json()
      return resume
    },
    async getFleet(signal) {
      const fleet: components['schemas']['FleetResponse'] = await (await request('/api/fleet', { signal })).json()
      return fleet
    },
    async getCosts(signal) {
      const overview: components['schemas']['CostsOverview'] = await (await request('/api/costs', { signal })).json()
      return overview
    },
    async setFleetPrice(designation, price) {
      const body: components['schemas']['FleetPriceInput'] = price
      await request(`/api/prices/${encodeURIComponent(designation)}`, jsonRequest(body, 'PUT'))
    },
    async deleteFleetPrice(designation) {
      await request(`/api/prices/${encodeURIComponent(designation)}`, { method: 'DELETE' })
    },
    async getPartOffers(designation, signal) {
      const path = `/api/parts/${encodeURIComponent(designation)}/offers`
      const offers: components['schemas']['MarketOffers'] = await (await request(path, { signal })).json()
      return offers
    },
    async acceptPartOffer(designation, offer) {
      const body: components['schemas']['AcceptMarketOffer'] = offer
      await request(`/api/parts/${encodeURIComponent(designation)}/offers/accept`, jsonRequest(body))
    },
    async getNmckCsv() {
      return (await request('/api/costs/nmck.csv')).blob()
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
      const response = await request(page + query, { signal })
      const status = response.headers.get('X-Highlight')
      return {
        image: await response.blob(),
        highlightStatus: status === 'found' || status === 'partial' || status === 'not_found' ? status : 'none',
      }
    },
    async confirmInspection(body, signal) {
      return (await request('/api/inspection/confirm', { ...jsonRequest(body), signal })).json()
    },
    async listTickets(vehicleId, signal) {
      const query = new URLSearchParams({ vehicle_id: vehicleId })
      return (await request(`/api/tickets?${query}`, { signal })).json()
    },
    async updateTicketDraft(draftId, body) {
      const path = `/api/tickets/drafts/${encodeURIComponent(draftId)}`
      const patch: components['schemas']['DraftUpdate'] = body
      const updated: components['schemas']['TicketDraftView'] = await (await request(path, jsonRequest(patch, 'PATCH'))).json()
      return updated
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
