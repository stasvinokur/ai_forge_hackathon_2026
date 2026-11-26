import type { TicketSummary } from './ticket'

export type CheckStatus = 'normal' | 'anomaly' | 'check_failed'
export type SignalQuality = 'good' | 'warning' | 'bad'
export type Triage = 'normal' | 'attention' | 'quarantine' | 'in_repair'

export interface VehicleSummary {
  vehicle_id: string
  garage_no: string
  make: string
  model: string | null
  vehicle_type: string
  engine_model: string
  fuel: string
  last_session_id: string | null
  last_checked_at: string | null
  last_status: CheckStatus | null
  triage: Triage
}

export interface TrendPoint {
  session_id: string
  checked_at: string
  status: CheckStatus
  anomaly_score: number | null
}

export interface VehicleCheck extends TrendPoint {
  anomaly_type: string | null
  anomaly_title: string | null
  confidence: number | null
  signal_quality: SignalQuality
}

export interface VehicleDetail extends VehicleSummary {
  sessions: VehicleCheck[]
}

export interface VehicleTrend {
  points: TrendPoint[]
  threshold: number
  grey_zone: [number, number]
  observation: string
}

export interface VehicleHistory {
  vehicle: VehicleSummary
  checks: VehicleCheck[]
  tickets: TicketSummary[]
  trend: VehicleTrend
}

export const triagePresentation: Record<Triage, { label: string; dot: string }> = {
  normal: { label: 'Норма', dot: 'bg-emerald-400' },
  attention: { label: 'Требует внимания', dot: 'bg-amber-400' },
  quarantine: { label: 'Карантин', dot: 'bg-red-400' },
  in_repair: { label: 'Есть заявка', dot: 'bg-sky-400' },
}

export const checkStatusLabel: Record<CheckStatus, string> = {
  normal: 'Норма',
  anomaly: 'Отклонение',
  check_failed: 'Сбой записи',
}

const plateLetters: Record<string, string> = {
  А: 'A', В: 'B', Е: 'E', К: 'K', М: 'M', Н: 'H',
  О: 'O', Р: 'P', С: 'C', Т: 'T', У: 'Y', Х: 'X',
}

function normalizeNumber(value: string): string {
  return value.toUpperCase().replace(/[\s-]+/g, '').replace(/[АВЕКМНОРСТУХ]/g, (letter) => plateLetters[letter])
}

export function filterVehicles(vehicles: VehicleSummary[], query: string): VehicleSummary[] {
  const search = normalizeNumber(query)
  return vehicles.filter(({ vehicle_id, garage_no }) =>
    normalizeNumber(vehicle_id).includes(search) || normalizeNumber(garage_no).includes(search),
  )
}
