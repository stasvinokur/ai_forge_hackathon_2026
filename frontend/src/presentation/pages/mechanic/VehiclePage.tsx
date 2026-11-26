import { lazy, Suspense, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { useAuth } from '../../../application/auth'
import type { MechanicApi } from '../../../application/ports'
import { ApiError } from '../../../application/ports'
import type { SpeechInput } from '../../../application/speechInput'
import { useVehicleTickets } from '../../../application/tickets'
import { useVehicle } from '../../../application/vehicles'
import { checkStatusLabel, triagePresentation } from '../../../domain/vehicle'
import type { VehicleDetail } from '../../../domain/vehicle'
import { SessionDiagnosis } from './SessionDiagnosis'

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
  const triage = triagePresentation[vehicle.triage]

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
      <section className="panel" aria-labelledby="vehicle-title">
        <header className="min-w-0 wrap-anywhere">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
            <h1 id="vehicle-title" className="page-title tracking-wide">{vehicle.vehicle_id}</h1>
            <span className="inline-flex items-center gap-2 text-sm text-slate-200">
              <span className={`size-2.5 rounded-full ${triage.dot}`} aria-hidden="true" />
              {triage.label}
            </span>
          </div>
          <p className="mt-2 font-medium">{vehicle.make} · {vehicle.model ?? 'Модель не указана'}</p>
          <p className="text-sm text-slate-300">Гаражный № {vehicle.garage_no}</p>
          <p className="text-sm text-slate-300">Двигатель {vehicle.engine_model} · {vehicle.fuel}</p>
        </header>
      </section>
      <div role="tablist" aria-label="Карточка машины" onKeyDown={navigateTabs} className="grid grid-cols-2 gap-2">
        {tabs.map(({ id, label }) => (
          <button
            key={id}
            id={`vehicle-tab-${id}`}
            type="button"
            role="tab"
            aria-selected={tab === id}
            aria-controls={`vehicle-panel-${id}`}
            tabIndex={tab === id ? 0 : -1}
            className="secondary-button min-w-0 px-2 text-sm aria-selected:border-sky-300 aria-selected:bg-sky-950 aria-selected:text-sky-100"
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        id="vehicle-panel-diagnosis" role="tabpanel" aria-labelledby="vehicle-tab-diagnosis"
        hidden={tab !== 'diagnosis'} tabIndex={selected ? undefined : 0} className="grid min-w-0 gap-4"
      >
        {selected ? (
          <>
            <div className="panel grid gap-2">
              <label className="font-medium" htmlFor="session-select">Проверка</label>
              <select
                id="session-select"
                className="field min-w-0"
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
              <p className="text-sm text-slate-300">Статус проверки: {checkStatusLabel[selected.status]}</p>
            </div>
            <SessionDiagnosis
              key={selected.session_id}
              api={api}
              vehicleId={vehicle.vehicle_id}
              check={selected}
              engine={vehicle.engine_model}
              ticket={tickets.session}
              speechInput={speechInput}
              visible={tab === 'diagnosis'}
            />
          </>
        ) : <p className="panel text-slate-300">У машины пока нет проверок.</p>}
      </div>
      <div
        id="vehicle-panel-history" role="tabpanel" aria-labelledby="vehicle-tab-history"
        hidden={tab !== 'history'} tabIndex={0} className="grid min-w-0 gap-4"
      >
        {tab === 'history' && (
          <Suspense fallback={<p role="status" className="panel">Загружаем историю машины…</p>}>
            <VehicleHistoryTab api={api} vehicleId={vehicle.vehicle_id} receipts={tickets.tickets} />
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
    <main className="grid min-w-0 gap-4">
      <Link
        to={chief ? `/fleet/${encodeURIComponent(vehicleId)}` : '/mechanic'}
        className="flex min-h-11 w-fit items-center gap-2 rounded-lg px-2 text-slate-200 hover:bg-slate-800"
      >
        <span aria-hidden="true">←</span> {chief ? 'Карточка в парке' : 'Все машины'}
      </Link>
      {vehicle.isPending && <p role="status">Загружаем карточку машины…</p>}
      {vehicle.isError && (
        <div className="panel">
          <p role="alert">{notFound ? 'Машина не найдена.' : 'Не удалось загрузить карточку машины.'}</p>
          {!notFound && (
            <button className="secondary-button mt-3" onClick={() => void vehicle.refetch()}>
              Повторить
            </button>
          )}
        </div>
      )}
      {vehicle.data && <SelectedVehicle key={vehicle.data.vehicle_id} api={api} vehicle={vehicle.data} speechInput={speechInput} />}
    </main>
  )
}
