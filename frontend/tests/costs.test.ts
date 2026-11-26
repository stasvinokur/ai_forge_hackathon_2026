import { expect, test } from 'vitest'
import { formatCompactRubles, formatDelayCostChip, formatFailureEvidence, formatPlannedRepair, formatPriceSource, formatRubles, formatUnitPrice, parseFleetPrice } from '../src/domain/costs'

test('рубли форматируются по ru-RU с копейками для небольших сумм', () => {
  expect(formatRubles(27.5)).toBe('27,5\u00a0₽')
  expect(formatRubles(2580.25)).toBe('2\u00a0580\u00a0₽')
  expect(formatRubles(0)).toBe('0\u00a0₽')
  expect(formatRubles(null)).toBe('—')
})

test.each([
  [950.5, '950,5\u00a0₽'],
  [1_000, '1\u00a0тыс.\u00a0₽'],
  [764_300, '764\u00a0тыс.\u00a0₽'],
  [999_500, '1\u00a0млн\u00a0₽'],
  [2_200_000, '2,2\u00a0млн\u00a0₽'],
])('крупные суммы сокращаются для чипа: %s', (amount, expected) => {
  expect(formatCompactRubles(amount)).toBe(expected)
})

test('чип передаёт название узла и цену отказа', () => {
  expect(formatDelayCostChip({ failed_node: 'двигатель', failure_median: 2_200_000, n: 4 }))
    .toBe('отказ: двигатель ≈ 2,2\u00a0млн\u00a0₽')
})

test('текст планового ремонта показывает стоимость деталей и доступность ставки ЕИС', () => {
  const estimate = {
    code: 'F02', failed_node: 'двигатель', basis: 'Низкое давление масла', note: '', failure: null,
    planned_parts_rub: 9_400, labor_rate: { median: 1_200, n: 3, p25: 1_100, p75: 1_300 },
  }
  const coverage = { priced_count: 2, parts_count: 2 }
  expect(formatPlannedRepair(estimate, coverage))
    .toBe('детали ≈ 9\u00a0400\u00a0₽ + работа по нормам (ставка ≈ 1\u00a0200\u00a0₽/ч, медиана ЕИС)')
  expect(formatPlannedRepair({ ...estimate, labor_rate: { median: null, n: 0, p25: null, p75: null } }, coverage))
    .toBe('детали ≈ 9\u00a0400\u00a0₽ + работа по нормам (ставка по ЕИС недоступна)')
})

test.each([
  [0, 0, 'стоимость деталей неизвестна (нет цен ЕИС)'],
  [1, 9_400, 'детали ≈ 9\u00a0400\u00a0₽ (оценено 1 из 2 позиций)'],
])('текст планового ремонта указывает покрытие цен для %s позиций из 2', (priced_count, planned_parts_rub, parts) => {
  expect(formatPlannedRepair({ planned_parts_rub, labor_rate: { median: null, n: 0, p25: null, p75: null } }, {
    priced_count, parts_count: 2,
  })).toBe(`${parts} + работа по нормам (ставка по ЕИС недоступна)`)
})

test.each([[1, 'контракта'], [2, 'контрактов'], [5, 'контрактов'], [11, 'контрактов'], [21, 'контракта']])(
  'подпись медианы учитывает число контрактов: %s', (n, noun) => {
    expect(formatFailureEvidence({ n, min: 690_000, max: 838_000 }))
      .toBe(`медиана ${n} ${noun}, диапазон 690\u00a0000–838\u00a0000\u00a0₽`)
  },
)

test('одинаковые цены в диапазоне выводятся одной суммой', () => {
  expect(formatFailureEvidence({ n: 1, min: 1_234.5, max: 1_234.5 }))
    .toBe('медиана 1 контракта, диапазон 1\u00a0234,5\u00a0₽')
})

test('метки различают источники и форматируют статистику ЕИС', () => {
  expect(formatPriceSource('fleet')).toBe('Цена парка')
  expect(formatPriceSource('fleet', { fleet_source: 'fleet' })).toBe('Цена парка')
  expect(formatPriceSource('fleet', { fleet_source: 'internet' })).toBe('Цена поставщика (интернет)')
  expect(formatPriceSource('eis')).toBe('ЕИС')
  expect(formatPriceSource('eis', { n: 1, v_percent: null })).toBe('ЕИС: 1 контракт')
  expect(formatPriceSource('eis', { n: 3, v_percent: 0 })).toBe('ЕИС: 3 контракта, V 0 %')
  expect(formatPriceSource('eis', { n: 5, v_percent: 12.5 })).toBe('ЕИС: 5 контрактов, V 12,5 %')
  expect(formatPriceSource('eis_analog')).toBe('ЕИС по аналогам')
  expect(formatPriceSource('eis_reference')).toBe('Ориентир ЕИС — не обосновано')
  expect(formatPriceSource('none')).toBe('Нет данных ЕИС')
})

test('показывает цену поставщика за единицу с копейками', () => {
  expect(formatUnitPrice({ unit_price: 1199.5, fleet_source: 'internet' })).toBe('1\u00a0199,5\u00a0₽')
})

test('цена парка принимает положительные рубли с точкой или запятой', () => {
  expect(parseFleetPrice(' 12,5 ')).toBe(12.5)
  expect(parseFleetPrice('0.01')).toBe(0.01)
  for (const value of ['', '0', '-3', '12,6.5', 'Infinity', '0x10']) {
    expect(parseFleetPrice(value)).toBeNull()
  }
})
