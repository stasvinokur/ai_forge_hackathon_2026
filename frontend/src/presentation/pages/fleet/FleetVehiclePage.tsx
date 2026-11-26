import { Link, useParams } from 'react-router'
import { useFleet } from '../../../application/fleet'
import { ApiError } from '../../../application/ports'
import type { MechanicApi } from '../../../application/ports'
import { useVehicleHistory } from '../../../application/vehicles'
import { ticketReconciliationLabel } from '../../../domain/ticket'
import { triagePresentation } from '../../../domain/vehicle'
import { Button } from '../../components/Button'
import { HistoryChecksTable } from '../../components/HistoryChecksTable'
import { Panel } from '../../components/Panel'
import { Plate } from '../../components/Plate'
import { StatusPill } from '../../components/StatusPill'
import { TrendChart } from '../../components/TrendChart'
import { VehicleTicketHistory } from '../../components/VehicleTicketHistory'
import { triageTone } from './fleetStyles'

export default function FleetVehiclePage({ api }: { api: MechanicApi }) {
  const { vehicleId = '' } = useParams()
  const history = useVehicleHistory(api, vehicleId)
  const fleet = useFleet(api, 30_000)
  const vehicle = history.data?.vehicle
  const summary = fleet.data?.vehicles.find(({ vehicle_id }) => vehicle_id === vehicleId)
  const reconciliationStatus = summary?.needs_toir_check ? 'required'
    : fleet.isPending ? 'loading' : summary ? undefined : 'unavailable'
  const notFound = history.error instanceof ApiError && history.error.status === 404

  return (
    <main className="grid min-w-0 gap-5 sm:gap-6">
      {history.isPending && <Panel><p role="status">Загружаем историю машины…</p></Panel>}
      {history.isError && (
        <Panel>
          <p role="alert">{notFound ? 'Машина не найдена.' : 'Не удалось загрузить историю машины.'}</p>
          {!notFound && <Button variant="outline" className="mt-3" onClick={() => void history.refetch()}>Повторить</Button>}
        </Panel>
      )}
      {history.data && vehicle && (
        <>
          <Panel tone={vehicle.triage === 'quarantine' ? 'danger' : 'default'} className="flex flex-wrap items-center justify-between gap-4 wrap-anywhere">
            <div className="grid min-w-0 gap-1.5">
              <div className="mb-1.5 flex flex-wrap items-center gap-3">
                <h1 aria-label={vehicle.vehicle_id} className="min-w-0"><Plate vehicleId={vehicle.vehicle_id} size="lg" /></h1>
                <StatusPill tone={triageTone[vehicle.triage]}>{triagePresentation[vehicle.triage].label}</StatusPill>
                {summary?.needs_toir_check && <StatusPill tone="warn">{ticketReconciliationLabel}</StatusPill>}
              </div>
              <p className="font-bold">{vehicle.model ?? vehicle.make} · гаражный № <span className="font-mono">{vehicle.garage_no}</span></p>
              <p className="text-sm text-muted">Двигатель {vehicle.engine_model} · {vehicle.fuel}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                className="secondary-button inline-flex items-center text-sm text-text-2"
                to={`/fleet/audit?${new URLSearchParams({ vehicle: vehicle.vehicle_id })}`}
              >
                Журнал по машине
              </Link>
              <Link
                className="primary-button inline-flex items-center text-sm"
                to={`/mechanic/${encodeURIComponent(vehicle.vehicle_id)}`}
              >
                Открыть у механика
              </Link>
            </div>
          </Panel>
          <div className="grid min-w-0 items-start gap-4 xl:grid-cols-[minmax(0,1.9fr)_minmax(0,1fr)]">
            <div className="min-w-0 overflow-x-auto">
              <HistoryChecksTable checks={history.data.checks} />
            </div>
            <TrendChart trend={history.data.trend} />
          </div>
          <VehicleTicketHistory
            tickets={history.data.tickets}
            reconciliationStatus={reconciliationStatus}
          />
        </>
      )}
    </main>
  )
}
