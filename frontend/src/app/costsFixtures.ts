import type { CostPart, CostsOverview } from '../domain/costs'
import type { MarketOffers } from '../domain/partOffers'
import { priorityVehicle } from './fleetFixtures'

export const editableDesignation = 'МН/02'
export const pricePath = '/api/prices/%D0%9C%D0%9D%2F02'
export const offersPath = '/api/parts/%D0%9C%D0%9D%2F02/offers'
export const contractUrl = 'https://zakupki.gov.ru/epz/contract/contractCard/common-info.html?reestrNumber=123'
export const csv = '\uFEFFАртикул;Количество\nМН/02;1\n'

const evidence = { unit: 'шт.', n: 0, v_percent: null, min: null, max: null, reason: null, contracts: [] }
const noFleetPrice = { fleet_source: null, source_url: null }
export const pricedOffer = {
  title: 'Деталь <b>со склада</b>', url: 'https://supplier.example/item', domain: 'supplier.example',
  snippet: 'Есть на складе. Уточняйте условия доставки.', price_rub: 1199.5, delta_percent: -20.03,
}

export function marketOffersFixture(designation = editableDesignation): MarketOffers {
  return {
    designation, offers: [pricedOffer, {
      title: 'Деталь под заказ', url: 'https://order.example/item', domain: 'order.example',
      snippet: 'Наличие уточняйте у продавца.', price_rub: null, delta_percent: null,
    }],
    eis: { basis: 'justified', unit_price: 1500, n: 4, v_percent: 18 },
    cached_at: '2026-11-26T13:42:00Z', notice: null,
  }
}

const contract = { contract_no: '123', eis_url: contractUrl, unit_price: 9400, signed_at: '2025-07-23', region: 'Тульская область' }
const estimated: CostPart = {
  designation: 'НМ–01', name: 'Насос масляный', qty: 1, line_total: 9400,
  price: { ...evidence, ...noFleetPrice, unit_price: 9400, source: 'eis_reference', status: 'insufficient',
    n: 1, reason: 'Найден только один контракт.', contracts: [contract] },
}

export function costsFixture(saved?: number, sourceUrl: string | null = null): CostsOverview {
  const editable: CostPart = {
    designation: editableDesignation, name: 'Манометр', qty: 1, line_total: saved ?? null,
    price: { ...evidence, unit_price: saved ?? null, source: saved ? 'fleet' : 'none', source_url: sourceUrl,
      fleet_source: sourceUrl ? 'internet' : saved ? 'fleet' : null,
      status: saved ? 'saved' : 'insufficient' },
  }
  const parts: CostPart[] = [
    estimated,
    editable,
    { designation: 'ФМ-04', name: 'Фильтр масляный', qty: 2, line_total: 2000,
      price: { ...evidence, ...noFleetPrice, unit_price: 1000, source: 'eis', status: 'converged', n: 3, v_percent: 15.5 } },
    { designation: 'К-25', name: 'Клапан', qty: 2, line_total: 3000,
      price: { ...evidence, ...noFleetPrice, unit_price: 1500, source: 'eis_analog', status: 'converged', n: 4, v_percent: 22 } },
    { designation: 'Т-01', name: 'Трубка', qty: 1, line_total: 600,
      price: { ...evidence, ...noFleetPrice, fleet_source: 'fleet', unit_price: 600, source: 'fleet', status: 'saved' } },
  ]
  const totals = { parts_rub: 15000 + (saved ?? 0), justified_rub: 5600 + (saved ?? 0),
    reference_rub: 9400, unpriced_positions: saved ? 0 : 1 }
  const vehicleId = priorityVehicle.vehicle_id
  return {
    totals,
    tickets: [
      { ...totals, draft_id: 'draft-8', ticket_id: 'TKT-8', vehicle_id: vehicleId, engine_model: 'ЯМЗ-236М2',
        anomaly_type: 'F02', state: 'created', parts, priced_count: saved ? 5 : 4, parts_count: 5, delay_cost: null },
    ],
    purchase: parts.map(({ designation, qty, price, line_total }) => ({
      designation: designation.replace('–', '-'), qty_total: qty, vehicles: [vehicleId],
      unit_price: price.unit_price, total: line_total, source: price.source, parts_rub: line_total ?? 0,
      fleet_source: price.fleet_source, source_url: price.source_url,
      justified_rub: price.source === 'eis_reference' ? 0 : (line_total ?? 0),
      reference_rub: price.source === 'eis_reference' ? (line_total ?? 0) : 0,
      unpriced_positions: line_total === null ? 1 : 0,
    })),
    labor_rate: { median: null, n: 0, p25: null, p75: null, method: 'медиана цен исполненных контрактов' },
    source_note: 'Индекс исполненных контрактов ЕИС',
  }
}
