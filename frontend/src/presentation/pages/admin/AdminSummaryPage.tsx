import { useState } from 'react'
import type { FormEvent } from 'react'
import { useAdminSummary } from '../../../application/admin'
import type { AdminApi } from '../../../application/ports'
import type { AdminPeriod, AdminRank, RequestStatus } from '../../../domain/admin'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { SectionLabel } from '../../components/SectionLabel'
import { AdminFeedback, AdminField, inputClass, RequestStatusPill, requestStatuses } from './adminComponents'

function Ranking({ title, items }: { title: string; items: AdminRank[] }) {
  return (
    <Panel as="section" className="grid content-start gap-3">
      <SectionLabel as="h3">{title}</SectionLabel>
      {items.length ? (
        <ol className="divide-y divide-line-soft">
          {items.map((item) => (
            <li key={item.key} className="grid min-w-0 items-baseline gap-1 py-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-3">
              <strong className="wrap-anywhere">{item.key}</strong>
              <span className="text-sm text-muted">Запросы {item.requests} · сигналы {item.signals}</span>
            </li>
          ))}
        </ol>
      ) : <p className="text-muted">Нет данных за период.</p>}
    </Panel>
  )
}

export function AdminSummaryPage({ api }: { api: AdminApi }) {
  const [period, setPeriod] = useState<AdminPeriod>({})
  const [bySignals, setBySignals] = useState(false)
  const query = useAdminSummary(api, period)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    setPeriod({
      date_from: String(data.get('date_from') || '') || undefined,
      date_to: String(data.get('date_to') || '') || undefined,
    })
  }

  return (
    <main className="grid min-w-0 gap-4">
      <h2 className="display-heading text-lg font-bold">Сводка</h2>
      <Panel>
        <form className="grid min-w-0 items-end gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]" onSubmit={submit}>
          <AdminField label="Дата с"><input className={inputClass} name="date_from" type="date" /></AdminField>
          <AdminField label="Дата по"><input className={inputClass} name="date_to" type="date" /></AdminField>
          <Button type="submit">Показать за период</Button>
        </form>
      </Panel>
      <AdminFeedback pending={query.isPending} failed={query.isError} retry={() => void query.refetch()} />
      {query.data && (
        <>
          <div className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {(Object.keys(requestStatuses) as RequestStatus[]).map((status) => (
              <Panel key={status} className="grid content-start gap-3">
                <RequestStatusPill status={status} />
                <p className="display-heading text-2xl font-bold tabular-nums">{query.data.counts[status] ?? 0}</p>
              </Panel>
            ))}
          </div>
          <div role="group" aria-label="Порядок в сводке" className="flex flex-wrap gap-2">
            <Button variant={bySignals ? 'outline' : 'primary'} aria-pressed={!bySignals} onClick={() => setBySignals(false)}>По запросам</Button>
            <Button variant={bySignals ? 'primary' : 'outline'} aria-pressed={bySignals} onClick={() => setBySignals(true)}>По сигналам</Button>
          </div>
          <div className="grid gap-3 lg:grid-cols-2">
            <Ranking title={bySignals ? 'Машины по числу сигналов' : 'Машины по числу запросов'} items={bySignals ? query.data.top_vehicles_by_signals : query.data.top_vehicles} />
            <Ranking title={bySignals ? 'Механики по числу сигналов' : 'Механики по числу запросов'} items={bySignals ? query.data.top_mechanics_by_signals : query.data.top_mechanics} />
          </div>
        </>
      )}
    </main>
  )
}
