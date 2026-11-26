import { expect, test } from 'vitest'
import { mechanicVehicleStatus, recentCheckScores } from '../src/domain/mechanicVehicle'
import type { TrendPoint, VehicleSummary } from '../src/domain/vehicle'

const vehicle: VehicleSummary = {
  vehicle_id: 'T792HO98', garage_no: 'Г-112', make: 'Урал', model: null, vehicle_type: 'грузовой',
  engine_model: 'ЯМЗ-236М2', fuel: 'дизель', last_session_id: null, last_checked_at: null,
  last_status: null, triage: 'normal',
}

test.each([
  ['normal', null, 'unchecked'],
  ['normal', 'normal', 'normal'],
  ['attention', 'anomaly', 'attention'],
  ['attention', 'check_failed', 'check_failed'],
  ['quarantine', 'check_failed', 'quarantine'],
  ['in_repair', 'check_failed', 'in_repair'],
] as const)('учитывает статус проверки и состояние машины: %s / %s', (triage, last_status, expected) => {
  expect(mechanicVehicleStatus({ ...vehicle, triage, last_status })).toBe(expected)
})

function point(day: number, score: number | null, status: TrendPoint['status'] = 'normal'): TrendPoint {
  return { session_id: `S-${day}`, checked_at: `2026-11-${day}T12:00:00Z`, anomaly_score: score, status }
}

test('берёт последние шесть оценок до выбранной проверки и сохраняет пропуск при сбое', () => {
  const checks = [
    point(18, 0.9), point(16, 0.6), point(14, 0.4, 'check_failed'), point(12, 0.2),
    point(10, 0.1), point(11, 0), point(15, 0.45), point(13, null),
  ]
  expect(recentCheckScores(checks, point(16, 0.65, 'anomaly'))).toEqual([0, 0.2, null, null, 0.45, 0.65])
  expect(recentCheckScores([], point(18, 0.9, 'check_failed'))).toEqual([null])
})
