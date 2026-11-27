import type { Role } from './auth'

export type AccessKind = 'api' | 'page' | 'login' | 'login_failed' | 'logout'

export interface AccessFilters {
  login?: string
  kind?: readonly AccessKind[]
  ip?: string
  from?: string
  to?: string
  limit: number
  offset: number
}

export interface AccessEvent {
  id: number
  ts: string
  kind: AccessKind
  login: string | null
  role: Role | null
  method: string
  path: string
  route: string | null
  status: number
  duration_ms: number
  ip: string | null
  user_agent: string
  session_hash: string | null
}

export interface AccessVisit {
  id: number
  login: string | null
  role: Role | null
  ip: string | null
  browser: string | null
  os: string | null
  first_at: string
  last_at: string
  event_count: number
  pages: string[]
}
