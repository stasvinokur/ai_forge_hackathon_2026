import type { ReactNode } from 'react'
import { pricesUnavailableMessage, useCosts, useNmckCsv } from '../../../application/costs'
import type { MechanicApi } from '../../../application/ports'
import { formatRubles, formatUnitPrice, normalizePartDesignation } from '../../../domain/costs'
import type { CostsOverview } from '../../../domain/costs'
import { CostTicketCard, PriceSourceBadge } from './CostDetails'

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
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]">
      <div className="panel col-span-2 sm:col-span-1">
        <dt className="text-sm text-slate-200">Детали по открытым заявкам</dt>
        <dd className="mt-2 text-2xl font-semibold tabular-nums">{formatRubles(totals.parts_rub)}</dd>
        <dd className="mt-1 flex flex-wrap gap-x-2 gap-y-1 text-sm">
          <span className="text-emerald-200">обосновано {formatRubles(totals.justified_rub)}</span>
          <span aria-hidden="true" className="text-slate-300">·</span>
          <span className="text-amber-200">ориентир {formatRubles(totals.reference_rub)}</span>
        </dd>
      </div>
      <div className="panel">
        <dt className="text-sm text-slate-200">Позиций без цены</dt>
        <dd className="mt-2 text-2xl font-semibold tabular-nums">{totals.unpriced_positions}</dd>
      </div>
      <div className="panel">
        <dt className="text-sm text-slate-200">Машин с заявками</dt>
        <dd className="mt-2 text-2xl font-semibold tabular-nums">{vehicles.size}</dd>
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
    <td role="cell" className={`grid grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)] items-baseline gap-2 px-3 py-1 wrap-anywhere lg:table-cell lg:py-3 ${numeric ? 'tabular-nums lg:text-right' : ''}`}>
      <span aria-hidden="true" className="text-slate-300 lg:hidden">{label}</span>
      <div className="min-w-0">{children}</div>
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
  if (!purchase.length) return <p className="panel text-slate-300">Позиций для закупки пока нет.</p>
  return (
    <table role="table" aria-labelledby="purchase-title" className="block w-full text-sm lg:table lg:table-fixed lg:border-collapse">
      <thead role="rowgroup" className="sr-only lg:not-sr-only lg:table-header-group">
        <tr role="row" className="border-b border-slate-600 text-left text-slate-300">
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
          <tr role="row" key={row.designation} className="block min-w-0 rounded-xl border border-slate-700 bg-slate-800/50 py-2 lg:table-row lg:rounded-none lg:border-x-0">
            <PurchaseCell label="Артикул"><span className="font-mono">{row.designation}</span></PurchaseCell>
            <PurchaseCell label="Наименование">{names.get(normalizePartDesignation(row.designation)) ?? row.designation}</PurchaseCell>
            <PurchaseCell label="Кол-во" numeric>{row.qty_total}</PurchaseCell>
            <PurchaseCell label="Машины">{row.vehicles.join(', ')}</PurchaseCell>
            <PurchaseCell label="Цена" numeric>{formatUnitPrice(row)}</PurchaseCell>
            <PurchaseCell label="Сумма" numeric>{formatRubles(row.total)}</PurchaseCell>
            <PurchaseCell label="Источник">
              {row.source === 'none' && row.parts_rub > 0
                ? <span className="text-slate-300">Разные оценки</span>
                : <PriceSourceBadge price={row} />}
            </PurchaseCell>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function CostsPage({ api }: { api: MechanicApi }) {
  const costs = useCosts(api)
  const csv = useNmckCsv(api)
  return (
    <main className="grid min-w-0 gap-5">
      <h1 className="page-title">Затраты и закупка</h1>
      {costs.isPending && <p role="status" className="panel">Загружаем затраты…</p>}
      {costs.isError && (
        <div className="panel">
          <p role="alert">
            {pricesUnavailableMessage(costs.error) ?? (costs.data ? 'Не удалось обновить затраты.' : 'Не удалось загрузить затраты.')}
            {costs.data && ' Показаны предыдущие данные.'}
          </p>
          <button type="button" className="secondary-button mt-3" onClick={() => void costs.refetch()}>Повторить</button>
        </div>
      )}
      {costs.data && (
        <>
          <CostMetrics totals={costs.data.totals} tickets={costs.data.tickets} />
          <section aria-labelledby="cost-tickets-title" className="grid min-w-0 gap-3">
            <h2 id="cost-tickets-title" className="text-lg font-semibold">Заявки</h2>
            {costs.data.tickets.length
              ? costs.data.tickets.map((ticket) => <CostTicketCard key={ticket.draft_id} api={api} ticket={ticket} />)
              : <p className="panel text-slate-300">Открытых заявок с деталями нет.</p>}
          </section>
          <section aria-labelledby="purchase-title" className="grid min-w-0 gap-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 id="purchase-title" className="text-lg font-semibold">Сводная закупка</h2>
              <button type="button" className="secondary-button max-w-full text-sm" disabled={csv.isPending}
                onClick={() => csv.mutate(undefined, { onSuccess: downloadCsv })}>
                {csv.isPending ? 'Скачиваем CSV…' : 'Скачать обоснование НМЦК (CSV)'}
              </button>
            </div>
            {csv.isError && <p role="alert" className="text-red-200">{pricesUnavailableMessage(csv.error) ?? 'Не удалось скачать обоснование НМЦК.'}</p>}
            <PurchaseTable purchase={costs.data.purchase} tickets={costs.data.tickets} />
          </section>
          <footer className="grid gap-1 text-sm text-slate-300 wrap-anywhere">
            {costs.data.source_note && <p>{costs.data.source_note}</p>}
            <p>Цены исполненных контрактов 44-ФЗ, НДС как в контракте. Ориентир — медиана найденных контрактов, когда методика Приказа № 567 не сходится.</p>
          </footer>
        </>
      )}
    </main>
  )
}
