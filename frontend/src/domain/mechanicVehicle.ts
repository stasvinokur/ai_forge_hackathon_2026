import type { TrendPoint, VehicleSummary } from './vehicle'

export type MechanicVehicleStatus = VehicleSummary['triage'] | 'check_failed' | 'unchecked'

export function mechanicVehicleStatus(vehicle: VehicleSummary): MechanicVehicleStatus {
  if (vehicle.triage === 'quarantine' || vehicle.triage === 'in_repair') return vehicle.triage
  if (vehicle.last_status === 'check_failed') return 'check_failed'
  return vehicle.last_status === null ? 'unchecked' : vehicle.triage
}

export function recentCheckScores(points: readonly TrendPoint[], selected: TrendPoint): (number | null)[] {
  // Для старой проверки показываем только то, что было известно на её дату.
  const cutoff = Date.parse(selected.checked_at)
  const previous = points.filter((point) =>
    point.session_id !== selected.session_id && Date.parse(point.checked_at) <= cutoff,
  )
  return [...previous, selected]
    .toSorted((left, right) => Date.parse(left.checked_at) - Date.parse(right.checked_at))
    .slice(-6)
    .map((point) => point.status === 'check_failed' ? null : point.anomaly_score)
}
