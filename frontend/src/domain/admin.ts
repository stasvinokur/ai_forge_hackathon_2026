import type { AnswerStatus } from './answerStatus'

export type RequestStatus = AnswerStatus | 'error'
export type SignalType = 'not_found' | 'conflict' | 'refused' | 'error' | 'inapplicable'
export type SignalState = 'open' | 'resolved'

export interface AdminPeriod {
  date_from?: string
  date_to?: string
}

export interface AdminFilters extends AdminPeriod {
  vehicle_id?: string
  login?: string
  status?: RequestStatus
  offset: number
  limit: number
}

export interface RequestContext {
  ts: string
  login: string
  vehicle_id: string
  garage_no: string | null
  engine_model: string | null
  question: string
}

export interface AdminRequest extends RequestContext {
  id: number
  session_id: string | null
  status: RequestStatus
  answer_kind: string | null
  latency_ms: number | null
  tokens_in: number | null
  tokens_out: number | null
  cached_tokens: number | null
  cost: string | null
  round_count: number | null
  tool_count: number
  has_error: boolean
  interrupted: boolean
  draft_id: string | null
  ticket_id: string | null
}

interface TraceUsage {
  prompt: number
  completion: number
  cached_tokens: number
  cost: string | null
}

export interface TraceCall {
  id: string
  name: string
  arguments: string
  result?: string | null
  error?: string | null
  at_ms?: number | null
}

export interface TraceAttempt {
  number: number
  latency_ms: number
  usage: TraceUsage | null
  error: string | null
  content?: string | null
  reasoning?: string | null
  reasoning_field?: string | null
  tool_calls: TraceCall[]
}

export interface TraceRound extends TraceAttempt {
  at_ms: number
  prompt_hash: string
  tool_choice: string
  error_detail: string | null
  attempts: TraceAttempt[]
}

export interface TraceEvent {
  name: string
  round: number | null
  at_ms: number
  data: string
}

export interface AdminRequestDetail extends AdminRequest {
  answer: Record<string, unknown> | null
  sources: unknown[]
  rounds: TraceRound[]
  events: TraceEvent[]
  error: string | null
  error_detail: string | null
}

export interface SignalResolution {
  login: string
  resolved_at: string
  note: string | null
}

export interface AdminSignal extends RequestContext {
  id: string
  request_id: number
  type: SignalType
  reason: string
  state: SignalState
  resolution: SignalResolution | null
}

export interface AdminRank {
  key: string
  requests: number
  signals: number
}

export interface AdminSummary {
  counts: Record<string, number>
  top_vehicles: AdminRank[]
  top_mechanics: AdminRank[]
  top_vehicles_by_signals: AdminRank[]
  top_mechanics_by_signals: AdminRank[]
}
