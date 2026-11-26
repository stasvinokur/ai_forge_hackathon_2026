import type { MechanicApi } from '../../../application/ports'
import { useVehicleHistory } from '../../../application/vehicles'
import type { TicketReceipt } from '../../../domain/ticket'
import { HistoryChecksTable } from '../../components/HistoryChecksTable'
import { TrendChart } from '../../components/TrendChart'
import { VehicleTicketHistory } from '../../components/VehicleTicketHistory'

export default function VehicleHistoryTab({ api, vehicleId, receipts }: {
  api: MechanicApi
  vehicleId: string
  receipts: TicketReceipt[]
}) {
  const history = useVehicleHistory(api, vehicleId)
  const data = history.data
  // Сразу показываем подтверждённую заявку, пока обновляется история машины.
  const tickets = [...(data?.tickets ?? []), ...receipts.filter((receipt) =>
    !data?.tickets.some(({ ticket_id }) => ticket_id === receipt.ticket_id),
  )]

  return (
    <>
      {history.isPending && <p role="status" className="panel">Загружаем историю машины…</p>}
      {history.isError && (
        <div className="panel">
          <p role="alert">Не удалось загрузить историю машины.</p>
          <button type="button" className="secondary-button mt-3" onClick={() => void history.refetch()}>
            Повторить
          </button>
        </div>
      )}
      {data && <TrendChart trend={data.trend} />}
      {(data || tickets.length > 0) && <VehicleTicketHistory tickets={tickets} />}
      {data && <HistoryChecksTable checks={data.checks} />}
    </>
  )
}
