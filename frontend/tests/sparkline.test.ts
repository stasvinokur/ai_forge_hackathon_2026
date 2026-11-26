import { expect, test } from 'vitest'
import { sparklineGeometry } from '../src/domain/sparkline'

test('сбой записи разделяет сегменты и сохраняет позиции проверок по оси X', () => {
  expect(sparklineGeometry([0, 0.25, null, 0.75, 1], 0.5, 48, 24)).toEqual({
    segments: [[{ x: 4, y: 20 }, { x: 14, y: 16 }], [{ x: 34, y: 8 }, { x: 44, y: 4 }]],
    thresholdY: 12,
  })
})

test('единственная проверка отображается по центру графика', () => {
  expect(sparklineGeometry([0.5], 0.75, 30, 24)).toEqual({
    segments: [[{ x: 15, y: 12 }]],
    thresholdY: 8,
  })
})

test.each([{ scores: [] }, { scores: [null, null] }])('рисует только порог при отсутствии значений для $scores', ({ scores }) => {
  expect(sparklineGeometry(scores, 0.5, 48, 24)).toEqual({ segments: [], thresholdY: 12 })
})
