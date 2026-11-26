import type { ReactNode } from 'react'
import { pricesUnavailableMessage, useCosts, useNmckCsv } from '../../../application/costs'
import type { MechanicApi } from '../../../application/ports'
import { formatRubles, formatUnitPrice, largestDelayCostTicket, normalizePartDesignation } from '../../../domain/costs'
import type { CostsOverview } from '../../../domain/costs'
import { Button } from '../../components/Button'
import { IconDoc } from '../../components/icons'
import { Panel } from '../../components/Panel'
import { CostTicketCard, PriceSourceBadge } from './CostDetails'
import { DelayCostComparison } from './DelayCostComparison'
import { fleetSectionTitle, fleetTitle } from './fleetStyles'

function downloadCsv(blob: Blob) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'nmck.csv'
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function CostMetrics({ totals, tickets }: Pick<CostsOverview, 'totals' | 'tickets'>) {
  const vehicles = new Set(tickets.map(({ vehicle_id }) => vehicle_id))
  const valueClass = 'mt-2 font-display text-2xl leading-tight font-bold tabular-nums sm:text-[32px]'
  return (
    <dl aria-label="Итоги" className="grid grid-cols-2 gap-3 wrap-anywhere md:grid-cols-[minmax(0,1.5fr)_repeat(2,minmax(0,1fr))]">
      <div className="panel col-span-2 md:col-span-1">
        <dt className="text-sm font-bold text-muted">Детали по открытым заявкам</dt>
        <dd className={valueClass}>{formatRubles(totals.parts_rub)}</dd>
        <dd className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs font-bold">
          <span className="text-ok-text">обосновано {formatRubles(totals.justified_rub)}</span>
          <span className="text-accent-hover">ориентир {formatRubles(totals.reference_rub)}</span>
        </dd>
      </div>
      <div className="panel">
        <dt className="text-sm font-bold text-muted">Позиций без цены</dt>
        <dd className={valueClass}>{totals.unpriced_positions}</dd>
      </div>
      <div className="panel">
        <dt className="text-sm font-bold text-muted">Машин с заявками</dt>
        <dd className={valueClass}>{vehicles.size}</dd>
      </div>
    </dl>
  )
}

function PurchaseCell({ label, children, numeric = false }: {
  label: string
  children: ReactNode
  numeric?: boolean
}) {
  return (
    <td role="cell" className={`grid grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)] items-baseline gap-2 px-3 py-1 align-top wrap-anywhere lg:table-cell lg:py-3 ${numeric ? 'lg:text-right' : ''}`}>
      <span aria-hidden="true" className="text-muted lg:hidden">{label}</span>
      <div className={numeric ? 'min-w-0 font-mono' : 'min-w-0'}>{children}</div>
    </td>
  )
}

function PurchaseTable({ purchase, tickets }: Pick<CostsOverview, 'purchase' | 'tickets'>) {
  const names = new Map<string, string>()
  for (const { parts } of tickets) {
    for (const { designation, name } of parts) {
      const key = normalizePartDesignation(designation)
      if (!names.has(key)) names.set(key, name)
    }
  }
  if (!purchase.length) return <p className="text-muted">Позиций для закупки пока нет.</p>
  return (
    <div className="min-w-0 overflow-x-auto">
      <table role="table" aria-labelledby="purchase-title" className="block w-full text-sm lg:table lg:min-w-[54rem] lg:table-fixed lg:border-collapse">
        <thead role="rowgroup" className="sr-only lg:not-sr-only lg:table-header-group">
          <tr role="row" className="border-b border-line text-left text-xs text-muted">
            <th role="columnheader" scope="col" className="w-[14%] px-3 py-2">Артикул</th>
            <th role="columnheader" scope="col" className="w-[22%] px-3 py-2">Наименование</th>
            <th role="columnheader" scope="col" className="w-[8%] px-3 py-2 text-right">Кол-во</th>
            <th role="columnheader" scope="col" className="w-[14%] px-3 py-2">Машины</th>
            <th role="columnheader" scope="col" className="w-[12%] px-3 py-2 text-right">Цена</th>
            <th role="columnheader" scope="col" className="w-[12%] px-3 py-2 text-right">Сумма</th>
            <th role="columnheader" scope="col" className="w-[18%] px-3 py-2">Источник</th>
          </tr>
        </thead>
        <tbody role="rowgroup" className="grid gap-2 lg:table-row-group">
          {purchase.map((row) => (
            <tr role="row" key={row.designation} className="block min-w-0 rounded-2xl border border-line bg-inset py-2 lg:table-row lg:rounded-none lg:border-x-0 lg:bg-transparent">
              <PurchaseCell label="Артикул"><span className="font-mono">{row.designation}</span></PurchaseCell>
              <PurchaseCell label="Наименование">{names.get(normalizePartDesignation(row.designation)) ?? row.designation}</PurchaseCell>
              <PurchaseCell label="Кол-во" numeric>{row.qty_total}</PurchaseCell>
              <PurchaseCell label="Машины"><span className="font-mono">{row.vehicles.join(', ')}</span></PurchaseCell>
              <PurchaseCell label="Цена" numeric>{formatUnitPrice(row)}</PurchaseCell>
              <PurchaseCell label="Сумма" numeric>{formatRubles(row.total)}</PurchaseCell>
              <PurchaseCell label="Источник">
                {row.source === 'none' && row.parts_rub > 0
                  ? <span className="text-muted">Разные оценки</span>
                  : <PriceSourceBadge price={row} />}
              </PurchaseCell>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function CostsPage({ api }: { api: MechanicApi }) {
  const costs = useCosts(api)
  const csv = useNmckCsv(api)
  const featured = largestDelayCostTicket(costs.data?.tickets ?? [])
  return (
    <main className="grid min-w-0 gap-5 sm:gap-6">
      <h1 className={fleetTitle}>Затраты и закупка</h1>
      {costs.isPending && <Panel><p role="status">Загружаем затраты…</p></Panel>}
      {costs.isError && (
        <Panel>
          <p role="alert">
            {pricesUnavailableMessage(costs.error) ?? (costs.data ? 'Не удалось обновить затраты.' : 'Не удалось загрузить затраты.')}
            {costs.data && ' Показаны предыдущие данные.'}
          </p>
          <Button variant="outline" className="mt-3" onClick={() => void costs.refetch()}>Повторить</Button>
        </Panel>
      )}
      {costs.data && (
        <>
          {featured && <DelayCostComparison ticket={featured} hero />}
          <CostMetrics totals={costs.data.totals} tickets={costs.data.tickets} />
          <section aria-labelledby="cost-tickets-title" className="grid min-w-0 gap-3">
            <h2 id="cost-tickets-title" className={fleetSectionTitle}>Заявки</h2>
            {costs.data.tickets.length
              ? costs.data.tickets.map((ticket) => <CostTicketCard key={ticket.draft_id} api={api} ticket={ticket} />)
              : <Panel><p className="text-muted">Открытых заявок с деталями нет.</p></Panel>}
          </section>
          <Panel as="section" aria-labelledby="purchase-title" className="grid gap-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 id="purchase-title" className={fleetSectionTitle}>Сводная закупка</h2>
              <Button size="lg" className="max-w-full" disabled={csv.isPending}
                onClick={() => csv.mutate(undefined, { onSuccess: downloadCsv })}>
                <IconDoc size={18} className="shrink-0" />
                {csv.isPending ? 'Скачиваем CSV…' : 'Обоснование НМЦК (CSV)'}
              </Button>
            </div>
            {csv.isError && <p role="alert" className="text-danger-text">{pricesUnavailableMessage(csv.error) ?? 'Не удалось скачать обоснование НМЦК.'}</p>}
            <PurchaseTable purchase={costs.data.purchase} tickets={costs.data.tickets} />
            <footer className="grid gap-1 border-t border-line-soft pt-3 text-xs text-muted wrap-anywhere">
              {costs.data.source_note && <p>{costs.data.source_note}</p>}
              <p>Цены исполненных контрактов 44-ФЗ, НДС как в контракте. Ориентир — медиана найденных контрактов, когда методика Приказа № 567 не сходится.</p>
            </footer>
          </Panel>
        </>
      )}
    </main>
  )
}
