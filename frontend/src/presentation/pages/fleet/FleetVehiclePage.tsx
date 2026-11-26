import { Link, useParams } from 'react-router'
import { ApiError } from '../../../application/ports'
import type { MechanicApi } from '../../../application/ports'
import { useVehicleHistory } from '../../../application/vehicles'
import { triagePresentation } from '../../../domain/vehicle'
import { HistoryChecksTable } from '../../components/HistoryChecksTable'
import { TrendChart } from '../../components/TrendChart'
import { VehicleTicketHistory } from '../../components/VehicleTicketHistory'

export default function FleetVehiclePage({ api }: { api: MechanicApi }) {
  const { vehicleId = '' } = useParams()
  const history = useVehicleHistory(api, vehicleId)
  const vehicle = history.data?.vehicle
  const triage = vehicle && triagePresentation[vehicle.triage]
  const notFound = history.error instanceof ApiError && history.error.status === 404

  return (
    <main className="grid min-w-0 gap-4">
      {history.isPending && <p role="status" className="panel">Загружаем историю машины…</p>}
      {history.isError && (
        <div className="panel">
          <p role="alert">{notFound ? 'Машина не найдена.' : 'Не удалось загрузить историю машины.'}</p>
          {!notFound && <button className="secondary-button mt-3" onClick={() => void history.refetch()}>Повторить</button>}
        </div>
      )}
      {history.data && vehicle && triage && (
        <>
          <header className="panel flex flex-wrap items-start justify-between gap-4 wrap-anywhere">
            <div className="grid min-w-0 gap-1">
              <p className="flex items-center gap-2 text-sm font-medium">
                <span className={`size-2.5 shrink-0 rounded-full ${triage.dot}`} aria-hidden="true" /> {triage.label}
              </p>
              <h1 className="page-title tracking-wide">{vehicle.vehicle_id}</h1>
              <p className="text-slate-200">{vehicle.model ?? vehicle.make} · гаражный № {vehicle.garage_no}</p>
              <p className="text-sm text-slate-300">Двигатель {vehicle.engine_model} · {vehicle.fuel}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                className="secondary-button flex items-center hover:bg-slate-700"
                to={`/fleet/audit?${new URLSearchParams({ vehicle: vehicle.vehicle_id })}`}
              >
                Журнал по машине
              </Link>
              <Link
                className="primary-button flex items-center hover:bg-amber-300"
                to={`/mechanic/${encodeURIComponent(vehicle.vehicle_id)}`}
              >
                Открыть у механика
              </Link>
            </div>
          </header>
          <div className="grid min-w-0 items-start gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
            <HistoryChecksTable checks={history.data.checks} />
            <TrendChart trend={history.data.trend} />
          </div>
          <VehicleTicketHistory tickets={history.data.tickets} />
        </>
      )}
    </main>
  )
}
