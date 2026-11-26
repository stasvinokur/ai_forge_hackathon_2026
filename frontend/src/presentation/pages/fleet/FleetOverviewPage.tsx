import { Link, useSearchParams } from 'react-router'
import { useCosts } from '../../../application/costs'
import { useFleet } from '../../../application/fleet'
import type { MechanicApi } from '../../../application/ports'
import { useTicketHistory } from '../../../application/tickets'
import { useVehicleHistory } from '../../../application/vehicles'
import { formatDelayCostChip, formatRubles, summarizeVehiclePartsCosts } from '../../../domain/costs'
import type { VehiclePartsCost } from '../../../domain/costs'
import type { FleetVehicle } from '../../../domain/fleet'
import { triagePresentation } from '../../../domain/vehicle'
import type { Triage } from '../../../domain/vehicle'

const statuses: Triage[] = ['normal', 'attention', 'quarantine', 'in_repair']
const plural = new Intl.PluralRules('ru-RU')
const checkNouns = { one: 'проверка', few: 'проверки' }
const counterColor: Record<Triage, string> = {
  normal: 'border-emerald-700 bg-emerald-950/45 text-emerald-200',
  attention: 'border-amber-700 bg-amber-950/45 text-amber-200',
  quarantine: 'border-red-700 bg-red-950/45 text-red-200',
  in_repair: 'border-sky-700 bg-sky-950/45 text-sky-200',
}

function TicketNumbers({ api, vehicleId }: { api: MechanicApi; vehicleId: string }) {
  const tickets = useTicketHistory(api, vehicleId)
  if (tickets.isPending) return <span role="status">Загружаем номер заявки…</span>
  if (tickets.isError || !tickets.data.length) return <span>Номер заявки недоступен</span>
  return <span>Заявки · {tickets.data.map(({ ticket_id }) => ticket_id).join(', ')}</span>
}

function RepeatCounts({ api, vehicle }: { api: MechanicApi; vehicle: FleetVehicle }) {
  const history = useVehicleHistory(api, vehicle.vehicle_id)
  if (!history.data) {
    return <p>Повторы кодов · {vehicle.repeat_codes.join(', ')} ({history.isPending ? 'загружаем количество' : 'количество недоступно'})</p>
  }
  const counts = new Map<string, number>()
  for (const check of history.data.checks) {
    if (check.status === 'anomaly' && check.anomaly_type) {
      counts.set(check.anomaly_type, (counts.get(check.anomaly_type) ?? 0) + 1)
    }
  }
  const repeats = vehicle.repeat_codes.flatMap((code) => {
    const count = counts.get(code) ?? 0
    const form = plural.select(count)
    const noun = form === 'one' || form === 'few' ? checkNouns[form] : 'проверок'
    return count > 1 ? [`${code} — ${count} ${noun}`] : []
  })
  return <p>Повторы кодов · {repeats.join(', ') || 'нет'}</p>
}

function FleetVehicleRow({ api, vehicle, partsCost }: { api: MechanicApi; vehicle: FleetVehicle; partsCost?: VehiclePartsCost }) {
  const triage = triagePresentation[vehicle.triage]
  return (
    <li className="panel grid gap-3 wrap-anywhere md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,1fr)]">
      <div className="min-w-0">
        <Link
          className="inline-flex min-h-11 items-center text-lg font-bold tracking-wide text-sky-200 underline-offset-4 hover:underline"
          to={`/fleet/${encodeURIComponent(vehicle.vehicle_id)}`}
        >
          {vehicle.vehicle_id}
        </Link>
        <p className="text-sm text-slate-200">{vehicle.model ?? vehicle.make}</p>
        <p className="text-sm text-slate-300">Двигатель {vehicle.engine_model}</p>
      </div>
      <div className="grid min-w-0 content-start gap-1">
        <p className="flex items-center gap-2 font-medium">
          <span className={`size-2.5 shrink-0 rounded-full ${triage.dot}`} aria-hidden="true" />
          {triage.label}
        </p>
        <p className="text-sm text-slate-200">{vehicle.reason}</p>
      </div>
      <div className="grid min-w-0 content-start gap-1 text-sm text-slate-300">
        {vehicle.repeat_codes.length ? <RepeatCounts api={api} vehicle={vehicle} /> : <p>Повторы кодов · нет</p>}
        {vehicle.has_ticket
          ? <TicketNumbers api={api} vehicleId={vehicle.vehicle_id} />
          : <p>{partsCost ? 'Заявок в ТОиР нет' : 'Заявок нет'}</p>}
        {(partsCost || vehicle.delay_cost) && (
          <div className="mt-1 flex min-w-0 flex-wrap items-start gap-2">
            {partsCost && (
              <p className="flex min-w-0 max-w-full flex-wrap items-baseline gap-x-2 rounded-md bg-slate-700 px-2 py-1 font-medium text-slate-100">
                <span>≈ {formatRubles(partsCost.rubles)} детали</span>
                {partsCost.hasReference && (
                  <>
                    <span aria-hidden="true" title="Сумма включает ориентиры ЕИС" className="text-amber-200">~</span>
                    <span className="sr-only">Сумма включает ориентиры ЕИС</span>
                  </>
                )}
              </p>
            )}
            {vehicle.delay_cost && (
              <p className="min-w-0 max-w-full rounded-md bg-amber-950 px-2 py-1 font-medium text-amber-200 tabular-nums">
                {formatDelayCostChip(vehicle.delay_cost)}
              </p>
            )}
          </div>
        )}
      </div>
    </li>
  )
}

export function FleetOverviewPage({ api }: { api: MechanicApi }) {
  const [filters, setFilters] = useSearchParams()
  const engine = filters.get('engine_model') || undefined
  const status = statuses.find((value) => value === filters.get('triage'))
  const allFleet = useFleet(api)
  const engineFleet = useFleet(api, engine, Boolean(engine))
  const costs = useCosts(api)
  const partsCosts = summarizeVehiclePartsCosts(costs.data?.tickets ?? [])
  const overview = engine ? engineFleet : allFleet
  const engines = [...new Set([
    ...(engine ? [engine] : []),
    ...(allFleet.data?.vehicles.map(({ engine_model }) => engine_model) ?? []),
  ])].sort((left, right) => left.localeCompare(right, 'ru'))
  const vehicles = overview.data?.vehicles.filter(({ triage }) => !status || triage === status) ?? []

  function setFilter(name: 'engine_model' | 'triage', value?: string) {
    const next = new URLSearchParams(filters)
    if (value) next.set(name, value)
    else next.delete(name)
    setFilters(next)
  }

  return (
    <main className="grid min-w-0 gap-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="page-title">Парк техники</h1>
        <label className="grid w-full min-w-0 gap-1 text-sm font-medium sm:w-64">
          Двигатель
          <select className="field" value={engine ?? ''} onChange={(event) => setFilter('engine_model', event.target.value)}>
            <option value="">Все двигатели</option>
            {engines.map((model) => <option key={model} value={model}>{model}</option>)}
          </select>
        </label>
      </div>
      {overview.isPending && <p role="status" className="panel">Загружаем сводку парка…</p>}
      {overview.isError && (
        <div className="panel">
          <p role="alert">Не удалось загрузить сводку парка.</p>
          <button className="secondary-button mt-3" onClick={() => void overview.refetch()}>Повторить</button>
        </div>
      )}
      {engine && allFleet.isError && (
        <button className="secondary-button w-fit" onClick={() => void allFleet.refetch()}>Обновить список двигателей</button>
      )}
      {overview.data && (
        <>
          <div role="group" aria-label="Фильтр по состоянию" className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-3">
            {statuses.map((value) => (
              <button
                key={value}
                type="button"
                aria-label={`${triagePresentation[value].label} ${overview.data.counts[value]}`}
                aria-pressed={status === value}
                className={`grid min-w-0 content-between gap-2 rounded-xl border p-3 text-left wrap-anywhere hover:brightness-125 aria-pressed:ring-2 aria-pressed:ring-current sm:p-4 ${counterColor[value]}`}
                onClick={() => setFilter('triage', status === value ? undefined : value)}
              >
                <span className="text-sm font-medium">{triagePresentation[value].label}</span>
                <span className="text-3xl leading-none font-semibold tabular-nums sm:text-4xl">{overview.data.counts[value]}</span>
              </button>
            ))}
          </div>
          <section aria-labelledby="priority-list-title" className="grid min-w-0 gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="priority-list-title" className="text-lg font-semibold">Приоритетный список</h2>
              {status && (
                <button type="button" className="secondary-button text-sm" onClick={() => setFilter('triage')}>
                  Все состояния
                </button>
              )}
            </div>
            {!vehicles.length && <p role="status" className="panel text-slate-300">Машины по выбранным фильтрам не найдены.</p>}
            <ol aria-labelledby="priority-list-title" className="grid min-w-0 gap-2">
              {vehicles.map((vehicle) => (
                <FleetVehicleRow key={vehicle.vehicle_id} api={api} vehicle={vehicle} partsCost={partsCosts.get(vehicle.vehicle_id)} />
              ))}
            </ol>
          </section>
        </>
      )}
    </main>
  )
}
