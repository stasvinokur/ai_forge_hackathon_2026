import type { AnswerStatus } from './answerStatus'
import type { TicketState, TicketSummary } from './ticket'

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

export interface VehicleListItem extends VehicleSummary {
  last_anomaly_type: string | null
  last_anomaly_score: number | null
  recent_scores: TrendPoint[]
  ticket_ids: string[]
  needs_toir_check: boolean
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

export interface ResumeExchange {
  id: number
  created_at: string
  login: string
  session_id: string | null
  anomaly_type: string | null
  anomaly_title: string | null
  question: string
  status: AnswerStatus | 'error'
  summary: string
  draft_id: string | null
  ticket_id: string | null
  inspection_confirmed: boolean
}

export interface ResumeTicket {
  draft_id: string
  ticket_id: string | null
  session_id: string
  anomaly_type: string
  state: TicketState
  created_by: string
  created_at: string
}

export interface VehicleResume {
  exchanges: ResumeExchange[]
  open_drafts: ResumeTicket[]
  tickets: ResumeTicket[]
  pending_reconciliation?: ResumeTicket[]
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

const cyrillicPlateLetters = Object.fromEntries(
  Object.entries(plateLetters).map(([cyrillic, latin]) => [latin, cyrillic]),
)

function normalizeNumber(value: string): string {
  return value.toUpperCase().replace(/[\s-]+/g, '').replace(/[АВЕКМНОРСТУХ]/g, (letter) => plateLetters[letter])
}

export function plateParts(vehicleId: string) {
  const match = /^([ABEKMHOPCTYX])(\d{3})([ABEKMHOPCTYX]{2})(\d{2,3})$/.exec(normalizeNumber(vehicleId))
  if (!match) return { letters1: '', digits: '', letters2: '', region: '', label: vehicleId }

  const [, first, digits, last, region] = match
  const letters1 = cyrillicPlateLetters[first]
  const letters2 = Array.from(last, (letter) => cyrillicPlateLetters[letter]).join('')
  return { letters1, digits, letters2, region, label: `${letters1} ${digits} ${letters2} ${region}` }
}

export function filterVehicles<T extends VehicleSummary>(vehicles: T[], query: string): T[] {
  const search = normalizeNumber(query)
  return vehicles.filter(({ vehicle_id, garage_no }) =>
    normalizeNumber(vehicle_id).includes(search) || normalizeNumber(garage_no).includes(search),
  )
}
