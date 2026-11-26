import { useState } from 'react'
import { Link } from 'react-router'
import type { MechanicApi } from '../../../application/ports'
import { useVehicles } from '../../../application/vehicles'
import { filterVehicles, triagePresentation } from '../../../domain/vehicle'

export function VehicleSelectPage({ api }: { api: MechanicApi }) {
  const vehicles = useVehicles(api)
  const [query, setQuery] = useState('')
  const matches = filterVehicles(vehicles.data ?? [], query)

  return (
    <main className="grid min-w-0 gap-4">
      <h1 className="page-title">Рабочее место механика</h1>
      <div className="grid min-w-0 gap-2">
        <label htmlFor="vehicle-search" className="font-medium">Госномер или гаражный номер</label>
        <input
          id="vehicle-search"
          className="field min-w-0"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          autoComplete="off"
          spellCheck={false}
        />
      </div>
      {vehicles.isPending && <p role="status">Загружаем список машин…</p>}
      {vehicles.isError && (
        <div className="panel">
          <p role="alert">Не удалось загрузить список машин.</p>
          <button className="secondary-button mt-3" onClick={() => void vehicles.refetch()}>
            Повторить
          </button>
        </div>
      )}
      {vehicles.isSuccess && matches.length === 0 && (
        <p role="status" className="text-slate-300">
          {vehicles.data.length ? 'Машины с таким номером не найдены.' : 'В парке пока нет машин.'}
        </p>
      )}
      <ul className="grid min-w-0 gap-2" aria-label="Машины">
        {matches.map((vehicle) => {
          const triage = triagePresentation[vehicle.triage]
          return (
            <li key={vehicle.vehicle_id} className="min-w-0">
              <Link
                to={`/mechanic/${encodeURIComponent(vehicle.vehicle_id)}`}
                className="panel grid min-h-11 grid-cols-[minmax(0,1fr)_auto] items-center gap-3 p-4 hover:border-slate-400"
              >
                <div className="min-w-0 wrap-anywhere">
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                    <span className="text-lg font-bold tracking-wide">{vehicle.vehicle_id}</span>
                    <span className="text-sm text-slate-300">{vehicle.garage_no}</span>
                  </div>
                  <p className="mt-1 text-sm text-slate-200">{vehicle.make} · {vehicle.model ?? 'Модель не указана'}</p>
                  <p className="text-sm text-slate-300">Двигатель {vehicle.engine_model}</p>
                  <p className="mt-1 flex items-center gap-2 text-sm text-slate-200">
                    <span aria-hidden="true" className={`size-2.5 shrink-0 rounded-full ${triage.dot}`} />
                    {triage.label}
                  </p>
                </div>
                <span aria-hidden="true" className="text-xl text-slate-400">›</span>
              </Link>
            </li>
          )
        })}
      </ul>
    </main>
  )
}
