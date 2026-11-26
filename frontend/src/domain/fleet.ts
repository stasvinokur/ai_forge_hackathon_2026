import type { Citation } from './agent'
import type { FleetDelayCost } from './costs'
import type { Triage, VehicleSummary } from './vehicle'

export interface FleetVehicle extends VehicleSummary {
  reason: string
  repeat_codes: string[]
  has_ticket: boolean
  delay_cost?: FleetDelayCost | null
}

export interface FleetOverview {
  counts: Record<Triage, number>
  vehicles: FleetVehicle[]
}

export interface AuditRecord {
  ts: string
  login: string
  event: string
  vehicle_id: string | null
  session_id: string | null
  question: string | null
  tools: string[]
  citations: Citation[]
  answer_kind: 'direct' | 'diagnostic' | null
  ticket_id: string | null
  tokens_in: number | null
  tokens_out: number | null
  cost: string | null
  latency_ms: number | null
}
