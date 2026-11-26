import { expect, test } from 'vitest'
import { filterFleetByEngine, latestFleetCheck } from '../src/domain/fleet'
import type { FleetOverview } from '../src/domain/fleet'
import { priorityVehicle } from '../src/app/fleetFixtures'

test('дата последней проверки учитывает смещение часового пояса', () => {
  const latest = '2026-11-20T21:00:00Z'
  expect(latestFleetCheck([
    { last_checked_at: null },
    { last_checked_at: latest },
    { last_checked_at: '2026-11-20T23:30:00+03:00' },
    { last_checked_at: 'неизвестно' },
  ])).toBe(latest)
  expect(latestFleetCheck([])).toBeNull()
})

test('фильтр двигателя сохраняет порядок машин и пересчитывает счётчики', () => {
  const attention = { ...priorityVehicle, vehicle_id: 'A100AA98', triage: 'attention' as const }
  const normal = { ...priorityVehicle, vehicle_id: 'B100BB98', engine_model: 'ЯМЗ-536', triage: 'normal' as const }
  const fleet: FleetOverview = {
    counts: { normal: 1, attention: 1, quarantine: 1, in_repair: 0 },
    vehicles: [priorityVehicle, attention, normal],
  }

  expect(filterFleetByEngine(fleet, undefined)).toBe(fleet)
  expect(filterFleetByEngine(fleet, priorityVehicle.engine_model)).toEqual({
    counts: { normal: 0, attention: 1, quarantine: 1, in_repair: 0 },
    vehicles: [priorityVehicle, attention],
  })
  expect(filterFleetByEngine(fleet, 'Неизвестный двигатель')).toEqual({
    counts: { normal: 0, attention: 0, quarantine: 0, in_repair: 0 }, vehicles: [],
  })
})
