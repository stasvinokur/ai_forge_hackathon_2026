import { useState } from 'react'
import { Link } from 'react-router'
import type { MechanicApi } from '../../../application/ports'
import { useVehicles } from '../../../application/vehicles'
import { mechanicVehicleStatus } from '../../../domain/mechanicVehicle'
import type { MechanicVehicleStatus } from '../../../domain/mechanicVehicle'
import { filterVehicles } from '../../../domain/vehicle'
import type { VehicleListItem } from '../../../domain/vehicle'
import { Button } from '../../components/Button'
import { IconBack, IconSearch } from '../../components/icons'
import { Panel } from '../../components/Panel'
import { Plate } from '../../components/Plate'
import { StatusPill } from '../../components/StatusPill'
import { statusTone } from '../../components/statusTone'
import { vehicleStatusView } from './vehicleStatus'

const date = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short' })
const score = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const filters = [
  ['all', 'Все'], ['quarantine', 'Карантин'], ['attention', 'Внимание'], ['normal', 'Норма'],
  ['in_repair', 'Есть заявка'], ['check_failed', 'Сбой записи'], ['unchecked', 'Нет проверок'],
] as const satisfies readonly (readonly [MechanicVehicleStatus | 'all', string])[]

function VehicleListCard({ vehicle }: { vehicle: VehicleListItem }) {
  const { label, tone } = vehicleStatusView[mechanicVehicleStatus(vehicle)]
  const { last_anomaly_type: code, last_anomaly_score: signal } = vehicle
  const reading = vehicle.last_status === 'check_failed' ? ''
    : [code, signal === null ? null : score.format(signal)].filter(Boolean).join(' · ')

  return (
    <li className="min-w-0">
      <Link
        to={`/mechanic/${encodeURIComponent(vehicle.vehicle_id)}`}
        className="grid min-h-11 min-w-0 gap-2.5 rounded-[20px] border border-line bg-panel px-4 py-3 hover:border-muted"
      >
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
          <Plate vehicleId={vehicle.vehicle_id} size="sm" />
          <StatusPill tone={tone}>{label}</StatusPill>
        </div>
        <div className="flex min-w-0 flex-wrap items-end justify-between gap-x-2 gap-y-1">
          <div className="min-w-0 wrap-anywhere">
            <p className="font-extrabold hyphens-auto wrap-break-word">{vehicle.model ?? vehicle.make}</p>
            <p className="text-xs leading-relaxed text-muted">
              {vehicle.garage_no} · {vehicle.engine_model}
              {vehicle.last_checked_at && <> · <time dateTime={vehicle.last_checked_at}>{date.format(new Date(vehicle.last_checked_at))}</time></>}
            </p>
          </div>
          <span className="flex max-w-full items-center gap-1.5">
            {reading && <span className="font-mono text-xs font-bold wrap-anywhere" style={{ color: tone === 'danger' ? 'var(--color-danger-text)' : statusTone[tone].color }}>{reading}</span>}
            <IconBack size={16} className="shrink-0 rotate-180 text-muted" />
          </span>
        </div>
      </Link>
    </li>
  )
}

export function VehicleSelectPage({ api }: { api: MechanicApi }) {
  const vehicles = useVehicles(api)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<(typeof filters)[number][0]>('all')
  const list = vehicles.data ?? []
  const statuses = new Set(list.map(mechanicVehicleStatus))
  const matches = filterVehicles(list, query).filter((vehicle) => filter === 'all' || mechanicVehicleStatus(vehicle) === filter)

  return (
    <main className="grid min-w-0 gap-3">
      <h1 aria-label="Рабочее место механика" className="display-heading max-w-[24ch] text-2xl leading-tight font-semibold">
        Какую машину проверяем?
      </h1>
      <div className="relative min-w-0">
        <label htmlFor="vehicle-search" className="sr-only">Госномер или гаражный номер</label>
        <IconSearch className="pointer-events-none absolute top-4 left-4 text-muted" />
        <input
          id="vehicle-search"
          className="h-[52px] w-full min-w-0 rounded-2xl border border-line bg-panel pr-3 pl-11 text-base placeholder:text-muted"
          type="search"
          placeholder="Госномер или гаражный №"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          autoComplete="off"
          spellCheck={false}
        />
      </div>
      {statuses.size > 0 && (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Статус машины">
          {filters.filter(([key]) => key === 'all' || key === filter || statuses.has(key)).map(([key, label]) => (
            <button
              key={key} type="button" aria-pressed={key === filter} onClick={() => setFilter(key)}
              className="inline-flex min-h-11 min-w-11 cursor-pointer items-center gap-1.5 rounded-full border border-line bg-panel px-3 text-sm font-bold hover:border-muted aria-pressed:border-text aria-pressed:bg-text aria-pressed:text-bg"
            >
              {key !== 'all' && key !== filter && <span aria-hidden="true" className="size-2 rounded-full" style={{ background: statusTone[vehicleStatusView[key].tone].color }} />}
              {label}
            </button>
          ))}
        </div>
      )}
      {vehicles.isPending && <p role="status">Загружаем список машин…</p>}
      {vehicles.isError && (
        <Panel>
          <p role="alert">Не удалось загрузить список машин.</p>
          <Button variant="outline" className="mt-3" onClick={() => void vehicles.refetch()}>Повторить</Button>
        </Panel>
      )}
      {vehicles.isSuccess && matches.length === 0 && (
        <p role="status" className="text-muted">
          {list.length === 0 ? 'В парке пока нет машин.' : filter === 'all' ? 'Машины с таким номером не найдены.' : 'Машины по текущим фильтрам не найдены.'}
        </p>
      )}
      <ul className="grid min-w-0 gap-2.5" aria-label="Машины">
        {matches.map((vehicle) => <VehicleListCard key={vehicle.vehicle_id} vehicle={vehicle} />)}
      </ul>
    </main>
  )
}
