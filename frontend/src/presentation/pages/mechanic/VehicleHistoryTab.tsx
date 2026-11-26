import type { useVehicleHistory } from '../../../application/vehicles'
import type { TicketReceipt } from '../../../domain/ticket'
import { Button } from '../../components/Button'
import { HistoryChecksTable } from '../../components/HistoryChecksTable'
import { Panel } from '../../components/Panel'
import { TrendChart } from '../../components/TrendChart'
import { VehicleTicketHistory } from '../../components/VehicleTicketHistory'

export default function VehicleHistoryTab({ history, receipts }: {
  history: ReturnType<typeof useVehicleHistory>
  receipts: TicketReceipt[]
}) {
  const data = history.data
  // Сразу показываем подтверждённую заявку, пока обновляется история машины.
  const tickets = [...(data?.tickets ?? []), ...receipts.filter((receipt) =>
    !data?.tickets.some(({ ticket_id }) => ticket_id === receipt.ticket_id),
  )]

  return (
    <>
      {history.isPending && <Panel role="status">Загружаем историю машины…</Panel>}
      {history.isError && (
        <Panel>
          <p role="alert">Не удалось загрузить историю машины.</p>
          <Button variant="outline" className="mt-3" onClick={() => void history.refetch()}>
            Повторить
          </Button>
        </Panel>
      )}
      {data && <TrendChart trend={data.trend} />}
      {(data || tickets.length > 0) && <VehicleTicketHistory tickets={tickets} />}
      {data && <HistoryChecksTable checks={data.checks} />}
    </>
  )
}
