import { expect, test } from 'vitest'
import { formatEisBenchmark, formatOfferComparison, formatOfferPriceConflict } from '../src/domain/partOffers'

const eis = { basis: 'justified', unit_price: 1500, n: 4, v_percent: 18 } as const
const normalizeSpaces = (text: string | undefined) => text?.replaceAll('\u00a0', ' ').replaceAll('\u202f', ' ')

test('форматирует старую и новую цену с копейками и случай устаревшего предложения', () => {
  expect(normalizeSpaces(formatOfferPriceConflict(1199.5, 1300.25)))
    .toBe('Цена у продавца изменилась: было 1 199,5 ₽, сейчас 1 300,25 ₽')
  expect(formatOfferPriceConflict(1199.5, null)).toBe('Предложение устарело, обновите поиск')
})

test.each([
  [-12.25, 'на 12,25 % ниже обоснованной цены ЕИС (1 500 ₽)'],
  [35.5, 'на 35,5 % выше обоснованной цены ЕИС (1 500 ₽)'],
  [0, 'Совпадает с обоснованной ценой ЕИС (1 500 ₽)'],
  [null, undefined],
])('форматирует разницу к обоснованной цене ЕИС (%s)', (delta, expected) => {
  expect(normalizeSpaces(formatOfferComparison(eis, delta))).toBe(expected)
})

test('форматирует оценку ЕИС и показывает справочный ориентир без процента', () => {
  const reference = { basis: 'reference', unit_price: 1500.25, n: 1, v_percent: null } as const
  const unavailable = { basis: null, unit_price: null, n: 0, v_percent: null }
  expect(normalizeSpaces(formatEisBenchmark(eis))).toBe('Обоснованная цена ЕИС 1 500 ₽')
  expect(normalizeSpaces(formatEisBenchmark(reference))).toBe('ориентир ЕИС 1 500,25 ₽ (не обосновано)')
  expect(formatOfferComparison(reference, -30)).toBeUndefined()
  expect(formatEisBenchmark(unavailable)).toBeUndefined()
  expect(formatOfferComparison(unavailable, -30)).toBeUndefined()
})
