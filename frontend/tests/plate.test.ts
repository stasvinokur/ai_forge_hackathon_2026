import { expect, test } from 'vitest'
import { plateParts } from '../src/domain/vehicle'

test.each([
  ['T792HO98', { letters1: 'Т', digits: '792', letters2: 'НО', region: '98', label: 'Т 792 НО 98' }],
  ['A001MC178', { letters1: 'А', digits: '001', letters2: 'МС', region: '178', label: 'А 001 МС 178' }],
  ['х 123 YТ-777', { letters1: 'Х', digits: '123', letters2: 'УТ', region: '777', label: 'Х 123 УТ 777' }],
  ['G-112', { letters1: '', digits: '', letters2: '', region: '', label: 'G-112' }],
])('разбирает госномер %s', (vehicleId, expected) => {
  expect(plateParts(vehicleId)).toEqual(expected)
})
