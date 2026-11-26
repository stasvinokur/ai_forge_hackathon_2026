import type { PartsOffer } from './agent'
import { formatExactRubles } from './costs'

interface ComparedOffer extends PartsOffer {
  price_rub: number | null
  delta_percent: number | null
}

interface EisComparison {
  basis: 'justified' | 'reference' | null
  unit_price: number | null
  n: number
  v_percent: number | null
}

export interface MarketOffers {
  designation: string
  offers: ComparedOffer[]
  eis: EisComparison
  cached_at: string | null
  notice: string | null
}

const percent = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })

export function formatOfferPriceConflict(previousPrice: number, currentPrice: number | null): string {
  if (currentPrice === null) return 'Предложение устарело, обновите поиск'
  return `Цена у продавца изменилась: было ${formatExactRubles(previousPrice)}, сейчас ${formatExactRubles(currentPrice)}`
}

export function formatEisBenchmark({ basis, unit_price }: EisComparison): string | undefined {
  if (basis === null || unit_price === null) return
  const price = formatExactRubles(unit_price)
  return basis === 'reference' ? `ориентир ЕИС ${price} (не обосновано)` : `Обоснованная цена ЕИС ${price}`
}

export function formatOfferComparison({ basis, unit_price }: EisComparison, delta: number | null): string | undefined {
  if (basis !== 'justified' || unit_price === null || delta === null) return
  const price = formatExactRubles(unit_price)
  if (delta === 0) return `Совпадает с обоснованной ценой ЕИС (${price})`
  const direction = delta < 0 ? 'ниже' : 'выше'
  return `на ${percent.format(Math.abs(delta))} % ${direction} обоснованной цены ЕИС (${price})`
}
