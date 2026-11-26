import { useState } from 'react'
import { Link, useParams } from 'react-router'
import type { MechanicApi } from '../../../application/ports'
import { ApiError } from '../../../application/ports'
import { useVehicleTickets } from '../../../application/tickets'
import { useVehicle } from '../../../application/vehicles'
import { checkStatusLabel, triagePresentation } from '../../../domain/vehicle'
import type { VehicleDetail } from '../../../domain/vehicle'
import { SessionDiagnosis } from './SessionDiagnosis'
import { VehicleTicketHistory } from './VehicleTicketHistory'

const checkDate = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })

function SelectedVehicle({ api, vehicle }: { api: MechanicApi; vehicle: VehicleDetail }) {
  const [selectedId, setSelectedId] = useState<string>()
  // По контракту список уже упорядочен от новых проверок к старым.
  const selected = vehicle.sessions.find(({ session_id }) => session_id === selectedId) ?? vehicle.sessions[0]
  const tickets = useVehicleTickets(api, vehicle.vehicle_id, selected?.session_id)
  const triage = triagePresentation[vehicle.triage]

  return (
    <>
      <section className="panel grid min-w-0 gap-4" aria-labelledby="vehicle-title">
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
        {selected ? (
          <div className="grid min-w-0 gap-2 border-t border-slate-700 pt-4">
            <label className="font-medium" htmlFor="session-select">Проверка</label>
            <select
              id="session-select"
              className="field min-w-0"
              value={selected.session_id}
              onChange={(event) => setSelectedId(event.target.value)}
            >
              {vehicle.sessions.map((check) => (
                <option key={check.session_id} value={check.session_id}>
                  {check.session_id} · {checkDate.format(new Date(check.checked_at))}
                </option>
              ))}
            </select>
            <p className="text-sm text-slate-300">Статус проверки: {checkStatusLabel[selected.status]}</p>
          </div>
        ) : <p className="text-slate-300">У машины пока нет проверок.</p>}
        <a href="#vehicle-history" className="flex min-h-11 w-fit items-center rounded-lg px-2 text-sky-200 hover:bg-slate-700">
          История машины
        </a>
      </section>
      {selected && (
        <SessionDiagnosis
          key={selected.session_id}
          api={api}
          vehicleId={vehicle.vehicle_id}
          check={selected}
          engine={vehicle.engine_model}
          ticket={tickets.session}
        />
      )}
      <VehicleTicketHistory tickets={tickets.tickets} pending={tickets.historyPending} failed={tickets.historyError} refresh={tickets.refreshHistory} />
    </>
  )
}

export function VehiclePage({ api }: { api: MechanicApi }) {
  const { vehicleId = '' } = useParams()
  const vehicle = useVehicle(api, vehicleId)
  const notFound = vehicle.error instanceof ApiError && vehicle.error.status === 404

  return (
    <main className="grid min-w-0 gap-4">
      <Link to="/mechanic" className="flex min-h-11 w-fit items-center gap-2 rounded-lg px-2 text-slate-200 hover:bg-slate-800">
        <span aria-hidden="true">←</span> Все машины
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
      {vehicle.data && <SelectedVehicle key={vehicle.data.vehicle_id} api={api} vehicle={vehicle.data} />}
    </main>
  )
}
