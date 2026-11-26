import type { Citation } from './agent'
import type { FleetDelayCost } from './costs'
import type { Triage, VehicleListItem } from './vehicle'

export interface FleetVehicle extends VehicleListItem {
  reason: string
  repeat_codes: string[]
  delay_cost?: FleetDelayCost | null
}

export interface FleetOverview {
  counts: Record<Triage, number>
  vehicles: FleetVehicle[]
}

export function filterFleetByEngine(fleet: FleetOverview, engine: string | undefined): FleetOverview {
  if (!engine) return fleet

  const vehicles = fleet.vehicles.filter(({ engine_model }) => engine_model === engine)
  const counts: FleetOverview['counts'] = { normal: 0, attention: 0, quarantine: 0, in_repair: 0 }
  for (const { triage } of vehicles) counts[triage]++
  return { counts, vehicles }
}

export function latestFleetCheck(vehicles: readonly Pick<FleetVehicle, 'last_checked_at'>[]): string | null {
  let latest: string | null = null
  let latestTime = -Infinity
  for (const { last_checked_at } of vehicles) {
    if (!last_checked_at) continue
    const time = Date.parse(last_checked_at)
    if (time > latestTime) {
      latest = last_checked_at
      latestTime = time
    }
  }
  return latest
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
