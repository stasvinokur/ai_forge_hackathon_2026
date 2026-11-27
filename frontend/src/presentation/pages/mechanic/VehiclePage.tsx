import { lazy, Suspense, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { useAuth } from '../../../application/auth'
import type { MechanicApi } from '../../../application/ports'
import { ApiError } from '../../../application/ports'
import type { SpeechInput } from '../../../application/speechInput'
import { useVehicleTickets } from '../../../application/tickets'
import { useVehicle, useVehicleHistory, useVehicleResume } from '../../../application/vehicles'
import { mechanicVehicleStatus } from '../../../domain/mechanicVehicle'
import { checkStatusLabel } from '../../../domain/vehicle'
import type { VehicleDetail } from '../../../domain/vehicle'
import { Button } from '../../components/Button'
import { IconBack } from '../../components/icons'
import { Panel } from '../../components/Panel'
import { Plate } from '../../components/Plate'
import { StatusPill } from '../../components/StatusPill'
import { SessionDiagnosis } from './SessionDiagnosis'
import { VehicleResumePanel } from './VehicleResumePanel'
import { vehicleStatusView } from './vehicleStatus'

const VehicleHistoryTab = lazy(() => import('./VehicleHistoryTab'))
const checkDate = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })
const tabs = [
  { id: 'diagnosis', label: 'Диагностика' },
  { id: 'history', label: 'История машины' },
] as const
type VehicleTab = (typeof tabs)[number]['id']

function SelectedVehicle({ api, vehicle, speechInput }: { api: MechanicApi; vehicle: VehicleDetail; speechInput: SpeechInput }) {
  const [params, setParams] = useSearchParams()
  const selectedId = params.get('session_id')
  const [tab, setTab] = useState<VehicleTab>('diagnosis')
  // По контракту список уже упорядочен от новых проверок к старым.
  const selected = vehicle.sessions.find(({ session_id }) => session_id === selectedId) ?? vehicle.sessions[0]
  const tickets = useVehicleTickets(api, vehicle.vehicle_id, selected?.session_id)
  const history = useVehicleHistory(api, vehicle.vehicle_id, tab === 'history')
  const resume = useVehicleResume(api, vehicle.vehicle_id, tab === 'diagnosis')
  const { label, tone } = vehicleStatusView[mechanicVehicleStatus(vehicle)]

  function navigateTabs(event: KeyboardEvent<HTMLDivElement>) {
    let next: VehicleTab
    switch (event.key) {
      case 'Home':
        next = 'diagnosis'
        break
      case 'End':
        next = 'history'
        break
      case 'ArrowLeft':
      case 'ArrowRight':
        next = tab === 'history' ? 'diagnosis' : 'history'
        break
      default:
        return
    }
    event.preventDefault()
    event.currentTarget.querySelector<HTMLButtonElement>(`#vehicle-tab-${next}`)?.focus()
    setTab(next)
  }

  return (
    <>
      <Panel as="section" className="grid min-w-0 gap-3" aria-labelledby="vehicle-title">
        <header className="flex flex-wrap items-start justify-between gap-3 wrap-anywhere">
          <Plate vehicleId={vehicle.vehicle_id} size="lg" />
          <StatusPill tone={tone}>{label}</StatusPill>
          <div className="w-full min-w-0">
            <h1 id="vehicle-title" className="display-heading text-base leading-snug font-semibold">{vehicle.model ?? vehicle.make}</h1>
            <p className="mt-1 text-xs text-muted">Гаражный № {vehicle.garage_no} · Двигатель {vehicle.engine_model} · {vehicle.fuel}</p>
          </div>
        </header>
        {selected && tab === 'diagnosis' && (
          <div className="grid min-w-0 gap-1.5">
            <label className="text-xs font-bold text-muted" htmlFor="session-select">Проверка</label>
            <select
              id="session-select"
              className="min-h-11 w-full min-w-0 rounded-xl border border-line bg-inset px-3 font-mono text-sm"
              value={selected.session_id}
              onChange={(event) => setParams((current) => {
                const next = new URLSearchParams(current)
                next.set('session_id', event.target.value)
                return next
              }, { replace: true })}
            >
              {vehicle.sessions.map((check) => (
                <option key={check.session_id} value={check.session_id}>
                  {check.session_id} · {checkDate.format(new Date(check.checked_at))}
                </option>
              ))}
            </select>
            <p className="text-xs text-muted">Статус проверки: {checkStatusLabel[selected.status]}</p>
          </div>
        )}
      </Panel>
      <div role="tablist" aria-label="Карточка машины" onKeyDown={navigateTabs} className="grid grid-cols-2 gap-1 rounded-2xl border border-line bg-panel p-1">
        {tabs.map(({ id, label }) => (
          <button
            key={id}
            id={`vehicle-tab-${id}`}
            type="button"
            role="tab"
            aria-selected={tab === id}
            aria-controls={`vehicle-panel-${id}`}
            tabIndex={tab === id ? 0 : -1}
            className="min-h-11 min-w-0 cursor-pointer rounded-xl px-2 text-sm font-bold text-text-2 hover:bg-line-soft aria-selected:bg-text aria-selected:text-bg"
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        id="vehicle-panel-diagnosis" role="tabpanel" aria-labelledby="vehicle-tab-diagnosis"
        hidden={tab !== 'diagnosis'} tabIndex={selected ? undefined : 0} className="min-w-0 space-y-4"
      >
        <VehicleResumePanel resume={resume.data} />
        {selected ? (
          <SessionDiagnosis
            key={selected.session_id}
            api={api}
            vehicleId={vehicle.vehicle_id}
            check={selected}
            sessions={vehicle.sessions}
            trend={history.data?.trend}
            engine={vehicle.engine_model}
            ticket={tickets.session}
            speechInput={speechInput}
            visible={tab === 'diagnosis'}
          />
        ) : <Panel><p className="text-muted">У машины пока нет проверок.</p></Panel>}
      </div>
      <div
        id="vehicle-panel-history" role="tabpanel" aria-labelledby="vehicle-tab-history"
        hidden={tab !== 'history'} tabIndex={0} className="min-w-0 space-y-4"
      >
        {tab === 'history' && (
          <Suspense fallback={<Panel role="status">Загружаем историю машины…</Panel>}>
            <VehicleHistoryTab history={history} receipts={tickets.tickets} />
          </Suspense>
        )}
      </div>
    </>
  )
}

export function VehiclePage({ api, speechInput }: { api: MechanicApi; speechInput: SpeechInput }) {
  const { vehicleId = '' } = useParams()
  const { user } = useAuth()
  const chief = user?.role === 'chief'
  const vehicle = useVehicle(api, vehicleId)
  const notFound = vehicle.error instanceof ApiError && vehicle.error.status === 404

  return (
    <main className="relative isolate grid min-w-0 gap-4 [--verdict-glow:var(--color-neutral)] has-[[data-verdict=red]]:[--verdict-glow:var(--color-danger)] has-[[data-verdict=green]]:[--verdict-glow:var(--color-ok)] has-[[data-verdict=yellow_preliminary]]:[--verdict-glow:var(--color-accent)]">
      <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-96 animate-glow bg-[radial-gradient(ellipse_at_top_left,color-mix(in_srgb,var(--verdict-glow)_26%,transparent),transparent_70%)]" />
      <Link
        to={chief ? `/fleet/${encodeURIComponent(vehicleId)}` : '/mechanic'}
        className="flex min-h-11 w-fit items-center gap-2 rounded-xl pr-3 text-sm font-bold text-text-2 hover:bg-line-soft"
      >
        <IconBack /> {chief ? 'Карточка в парке' : 'Все машины'}
      </Link>
      {vehicle.isPending && <p role="status">Загружаем карточку машины…</p>}
      {vehicle.isError && (
        <Panel>
          <p role="alert">{notFound ? 'Машина не найдена.' : 'Не удалось загрузить карточку машины.'}</p>
          {!notFound && (
            <Button variant="outline" className="mt-3" onClick={() => void vehicle.refetch()}>
              Повторить
            </Button>
          )}
        </Panel>
      )}
      {vehicle.data && <SelectedVehicle key={vehicle.data.vehicle_id} api={api} vehicle={vehicle.data} speechInput={speechInput} />}
    </main>
  )
}
