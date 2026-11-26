import type { TicketState } from './ticket'

type BenchmarkStatus = 'converged' | 'not_converged' | 'insufficient'
type PriceSource = 'fleet' | 'eis' | 'eis_analog' | 'eis_reference' | 'none'

interface PriceSourceInfo {
  source: PriceSource
  fleet_source: 'fleet' | 'internet' | null
  source_url: string | null
}

interface ContractPrice {
  contract_no: string
  eis_url: string
  unit_price: number
  signed_at: string
  region: string
}

interface PriceEvidence {
  unit: string | null
  n: number
  v_percent: number | null
  min: number | null
  max: number | null
  reason: string | null
  contracts: ContractPrice[]
}

export interface PartPrice extends PriceEvidence, PriceSourceInfo {
  unit_price: number | null
  status: BenchmarkStatus | 'saved'
}

export interface CostPart {
  designation: string
  name: string
  qty: number
  price: PartPrice
  line_total: number | null
}

interface CostTotals {
  parts_rub: number
  justified_rub: number
  reference_rub: number
  unpriced_positions: number
}

interface LaborRate {
  median: number | null
  n: number
  p25: number | null
  p75: number | null
}

interface FailureCost {
  median: number
  n: number
  min: number
  max: number
  method: string
  contracts: ContractPrice[]
}

export interface TicketDelayCost {
  code: string
  failed_node: string
  basis: string
  failure: FailureCost | null
  planned_parts_rub: number
  labor_rate: LaborRate
  note: string
}

export interface FleetDelayCost {
  failed_node: string
  failure_median: number
  n: number
}

export interface CostTicket extends CostTotals {
  draft_id: string
  ticket_id: string | null
  vehicle_id: string
  engine_model: string | null
  anomaly_type: string
  state: TicketState
  parts: CostPart[]
  priced_count: number
  parts_count: number
  delay_cost: TicketDelayCost | null
}

export interface PurchaseLine extends CostTotals, PriceSourceInfo {
  designation: string
  qty_total: number
  vehicles: string[]
  unit_price: number | null
  total: number | null
}

export interface CostsOverview {
  tickets: CostTicket[]
  purchase: PurchaseLine[]
  totals: CostTotals
  labor_rate: LaborRate & { method: string }
  source_note: string
}

const rublesWithKopeks = new Intl.NumberFormat('ru-RU', {
  style: 'currency', currency: 'RUB', minimumFractionDigits: 0, maximumFractionDigits: 2,
})
const wholeRubles = new Intl.NumberFormat('ru-RU', {
  style: 'currency', currency: 'RUB', maximumFractionDigits: 0,
})
const percentNumber = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })
const compactNumber = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
const plural = new Intl.PluralRules('ru-RU')

export function formatExactRubles(amount: number): string {
  return rublesWithKopeks.format(amount)
}

export function formatRubles(amount: number | null): string {
  if (amount === null) return '—'
  return Math.abs(amount) >= 1000 ? wholeRubles.format(amount) : formatExactRubles(amount)
}

export function formatCompactRubles(amount: number): string {
  const thousands = Math.round(Math.abs(amount) / 1000)
  if (thousands >= 1000) return `${compactNumber.format(amount / 1_000_000)}\u00a0млн\u00a0₽`
  if (Math.abs(amount) >= 1000) return `${Math.sign(amount) * thousands}\u00a0тыс.\u00a0₽`
  return formatRubles(amount)
}

export function formatDelayCostChip({ failed_node, failure_median }: FleetDelayCost): string {
  return `отказ: ${failed_node} ≈ ${formatCompactRubles(failure_median)}`
}

export function formatPlannedParts(
  plannedPartsRub: number,
  { priced_count, parts_count }: Pick<CostTicket, 'priced_count' | 'parts_count'>,
): string {
  const coverage = priced_count > 0 && priced_count < parts_count
    ? ` (оценено ${priced_count} из ${parts_count} позиций)`
    : ''
  return priced_count === 0
    ? 'стоимость деталей неизвестна (нет цен ЕИС)'
    : `детали ≈ ${formatRubles(plannedPartsRub)}${coverage}`
}

export function formatLaborRate({ median }: LaborRate): string {
  return median === null
    ? 'ставка по ЕИС недоступна'
    : `ставка ≈ ${formatRubles(median)}/ч, медиана ЕИС`
}

export function formatPlannedRepair(
  { planned_parts_rub, labor_rate }: Pick<TicketDelayCost, 'planned_parts_rub' | 'labor_rate'>,
  coverage: Pick<CostTicket, 'priced_count' | 'parts_count'>,
): string {
  return `${formatPlannedParts(planned_parts_rub, coverage)} + работа по нормам (${formatLaborRate(labor_rate)})`
}

export function delayCostShares(planned: number | null, failure: number) {
  const largest = Math.max(planned ?? 0, failure)
  return {
    planned: planned === null ? null : largest > 0 ? planned / largest : 0,
    failure: largest > 0 ? failure / largest : 0,
  }
}

export function largestDelayCostTicket<T extends Pick<CostTicket, 'delay_cost'>>(tickets: readonly T[]): T | undefined {
  let selected: T | undefined
  let highest = -Infinity
  for (const ticket of tickets) {
    const failure = ticket.delay_cost?.failure
    if (failure && failure.median > highest) {
      selected = ticket
      highest = failure.median
    }
  }
  return selected
}

export function formatFailureEvidence({ n, min, max }: Pick<FailureCost, 'n' | 'min' | 'max'>): string {
  const noun = plural.select(n) === 'one' ? 'контракта' : 'контрактов'
  const range = min === max ? formatExactRubles(min) : rublesWithKopeks.formatRange(min, max)
  return `медиана ${n} ${noun}, диапазон ${range}`
}

export function formatUnitPrice({ unit_price, fleet_source }: Pick<PartPrice, 'unit_price' | 'fleet_source'>): string {
  return fleet_source === 'internet' && unit_price !== null ? formatExactRubles(unit_price) : formatRubles(unit_price)
}

const sourceLabels: Record<PriceSource, string> = {
  fleet: 'Цена парка',
  eis: 'ЕИС',
  eis_analog: 'ЕИС по аналогам',
  eis_reference: 'Ориентир ЕИС — не обосновано',
  none: 'Нет данных ЕИС',
}

export function formatPriceSource(source: PriceSource, details?: Partial<Pick<PartPrice, 'n' | 'v_percent' | 'fleet_source'>>): string {
  if (source === 'fleet' && details?.fleet_source === 'internet') return 'Цена поставщика (интернет)'
  if (source !== 'eis' || details?.n === undefined) return sourceLabels[source]
  const { n, v_percent = null } = details
  const form = plural.select(n)
  const noun = form === 'one' ? 'контракт' : form === 'few' ? 'контракта' : 'контрактов'
  const variation = v_percent === null ? '' : `, V ${percentNumber.format(v_percent)} %`
  return `ЕИС: ${n} ${noun}${variation}`
}

export function parseFleetPrice(input: string): number | null {
  const normalized = input.trim().replace(',', '.')
  if (!/^\d+(?:\.\d+)?$/.test(normalized)) return null
  const amount = Number(normalized)
  return Number.isFinite(amount) && amount > 0 ? amount : null
}

export function normalizePartDesignation(designation: string): string {
  return designation.toUpperCase().replace(/\s+/g, '').replace(/[‐‑‒–—−]/g, '-')
}

export interface VehiclePartsCost {
  rubles: number
  hasReference: boolean
}

export function summarizeVehiclePartsCosts(tickets: readonly CostTicket[]): Map<string, VehiclePartsCost> {
  const byVehicle = new Map<string, VehiclePartsCost>()
  for (const ticket of tickets) {
    if (ticket.priced_count === 0) continue
    const previous = byVehicle.get(ticket.vehicle_id)
    byVehicle.set(ticket.vehicle_id, {
      rubles: (previous?.rubles ?? 0) + ticket.parts_rub,
      hasReference: Boolean(previous?.hasReference || ticket.reference_rub > 0),
    })
  }
  return byVehicle
}
