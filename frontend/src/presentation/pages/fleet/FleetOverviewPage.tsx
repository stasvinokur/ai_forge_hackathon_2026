import { useId } from 'react'
import { useSearchParams } from 'react-router'
import { useCosts } from '../../../application/costs'
import { useFleet } from '../../../application/fleet'
import type { MechanicApi } from '../../../application/ports'
import { summarizeVehiclePartsCosts } from '../../../domain/costs'
import { filterFleetByEngine, latestFleetCheck } from '../../../domain/fleet'
import type { FleetOverview } from '../../../domain/fleet'
import { urgencyMeaning } from '../../../domain/ticket'
import { triagePresentation } from '../../../domain/vehicle'
import type { Triage } from '../../../domain/vehicle'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { statusTone } from '../../components/statusTone'
import { FleetVehicleCard } from './FleetVehicleCard'
import { fleetSectionTitle, fleetTitle, triageTone } from './fleetStyles'

const statuses: Triage[] = ['normal', 'attention', 'quarantine', 'in_repair']
const date = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short' })
const number = new Intl.NumberFormat('ru-RU')
const plural = new Intl.PluralRules('ru-RU')
const counters = {
  normal: { label: 'Без отклонений по последней проверке', text: 'text-ok-text' },
  attention: { label: 'Нужен осмотр или повторная проверка', text: 'text-accent-hover' },
  quarantine: { label: urgencyMeaning.high, text: 'text-danger-text' },
  in_repair: { label: 'Зарегистрирована в ТОиР', text: 'text-info-text' },
}

function FleetCounts({ counts, status, onSelect }: {
  counts: FleetOverview['counts']
  status?: Triage
  onSelect: (value: Triage) => void
}) {
  const id = useId()
  const shareLabel = statuses.map((value) => `${triagePresentation[value].label.toLowerCase()} ${counts[value]}`).join(', ')
  return (
    <div className="grid gap-3">
      <div role="group" aria-label="Фильтр по состоянию" className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {statuses.map((value) => (
          <button
            key={value}
            type="button"
            aria-label={`${triagePresentation[value].label} ${counts[value]}`}
            aria-describedby={`${id}-${value}`}
            aria-pressed={status === value}
            className={`grid min-w-0 cursor-pointer content-start gap-2.5 rounded-[20px] border p-3.5 text-left wrap-anywhere hover:border-muted aria-pressed:ring-2 aria-pressed:ring-accent sm:p-5 ${value === 'quarantine'
              ? 'border-danger-line bg-linear-[160deg,var(--color-danger-deep),var(--color-panel)_80%]'
              : 'border-line bg-panel'}`}
            onClick={() => onSelect(value)}
          >
            <span className={`flex min-h-8 items-center gap-2 text-sm leading-tight font-extrabold md:min-h-0 ${counters[value].text}`}>
              <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full" style={{ backgroundColor: statusTone[triageTone[value]].color }} />
              {triagePresentation[value].label}
            </span>
            <span className="font-display text-3xl leading-none font-bold tabular-nums sm:text-[44px]">{number.format(counts[value])}</span>
            <span id={`${id}-${value}`} className="text-xs leading-snug text-muted sm:text-sm">{counters[value].label}</span>
          </button>
        ))}
      </div>
      <div role="img" aria-label={`Доли парка: ${shareLabel}`} className="flex h-3 gap-[3px] overflow-hidden rounded-full bg-line-soft">
        {statuses.filter((value) => counts[value] > 0).map((value) => (
          <span key={value} style={{ flexGrow: counts[value], flexBasis: 0, backgroundColor: statusTone[triageTone[value]].color }} />
        ))}
      </div>
    </div>
  )
}

export function FleetOverviewPage({ api }: { api: MechanicApi }) {
  const [filters, setFilters] = useSearchParams()
  const engine = filters.get('engine_model') || undefined
  const status = statuses.find((value) => value === filters.get('triage'))
  const fleet = useFleet(api)
  const costs = useCosts(api)
  const partsCosts = summarizeVehiclePartsCosts(costs.data?.tickets ?? [])
  const overview = fleet.data && filterFleetByEngine(fleet.data, engine)
  const engines = [...new Set([
    ...(engine ? [engine] : []),
    ...(fleet.data?.vehicles.map(({ engine_model }) => engine_model) ?? []),
  ])].sort((left, right) => left.localeCompare(right, 'ru'))
  const vehicles = overview?.vehicles.filter(({ triage }) => !status || triage === status) ?? []
  const total = overview ? statuses.reduce((sum, value) => sum + overview.counts[value], 0) : 0
  const form = plural.select(total)
  const noun = form === 'one' ? 'машина' : form === 'few' ? 'машины' : 'машин'
  const latest = overview ? latestFleetCheck(overview.vehicles) : null

  function setFilter(name: 'engine_model' | 'triage', value?: string) {
    const next = new URLSearchParams(filters)
    if (value) next.set(name, value)
    else next.delete(name)
    setFilters(next)
  }

  return (
    <main className="grid min-w-0 gap-5 sm:gap-6">
      <header className="flex min-w-0 flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 aria-label="Парк техники" className={fleetTitle}>Парк сегодня</h1>
          {overview && (
            <p className="mt-2 text-muted">
              {number.format(total)} {noun} · {latest
                ? <>последние акустические проверки до <time dateTime={latest}>{date.format(new Date(latest))}</time></>
                : 'дат проверок пока нет'}
            </p>
          )}
        </div>
        <label className="grid w-full min-w-0 gap-1.5 text-sm font-bold text-muted sm:w-60 md:w-auto md:grid-cols-[auto_minmax(11rem,1fr)] md:items-center md:gap-3">
          Двигатель
          <select className="field bg-panel text-sm text-text" value={engine ?? ''} onChange={(event) => setFilter('engine_model', event.target.value)}>
            <option value="">Все двигатели</option>
            {engines.map((model) => <option key={model} value={model}>{model}</option>)}
          </select>
        </label>
      </header>
      {fleet.isPending && <Panel><p role="status">Загружаем сводку парка…</p></Panel>}
      {fleet.isError && (
        <Panel>
          <p role="alert">Не удалось загрузить сводку парка.</p>
          <Button variant="outline" className="mt-3" onClick={() => void fleet.refetch()}>Повторить</Button>
        </Panel>
      )}
      {overview && (
        <>
          <FleetCounts counts={overview.counts} status={status} onSelect={(value) => setFilter('triage', status === value ? undefined : value)} />
          <section aria-labelledby="priority-list-title" className="grid min-w-0 gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="priority-list-title" className={fleetSectionTitle}>Приоритетный список</h2>
              {status && <Button variant="outline" onClick={() => setFilter('triage')}>Все состояния</Button>}
            </div>
            {!vehicles.length && <Panel><p role="status" className="text-muted">Машины по выбранным фильтрам не найдены.</p></Panel>}
            <ol aria-labelledby="priority-list-title" className="grid min-w-0 grid-cols-[repeat(auto-fill,minmax(min(100%,18.5rem),1fr))] gap-3">
              {vehicles.map((vehicle) => (
                <FleetVehicleCard
                  key={vehicle.vehicle_id}
                  vehicle={vehicle}
                  partsCost={partsCosts.get(vehicle.vehicle_id)}
                />
              ))}
            </ol>
          </section>
        </>
      )}
    </main>
  )
}
