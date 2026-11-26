import { urgencyLabel } from '../../../domain/ticket'
import type { TicketReceipt } from '../../../domain/ticket'

export function VehicleTicketHistory({ tickets, pending, failed, refresh }: {
  tickets: TicketReceipt[]
  pending: boolean
  failed: boolean
  refresh: () => void
}) {
  return (
    <section className="panel grid min-w-0 gap-3 wrap-anywhere" aria-labelledby="vehicle-history">
      <h2 id="vehicle-history" className="text-lg font-semibold">История машины</h2>
      <h3 className="font-medium">Заявки в ТОиР</h3>
      {pending && <p role="status" className="text-sm text-slate-300">Загружаю заявки…</p>}
      {failed && (
        <div className="grid gap-2">
          <p role="alert" className="text-red-200">Не удалось загрузить заявки.</p>
          <button type="button" className="secondary-button w-fit" onClick={refresh}>Обновить заявки</button>
        </div>
      )}
      {tickets.length > 0 ? (
        <ul className="grid gap-2">
          {tickets.map((ticket) => (
            <li key={ticket.ticket_id} className="rounded-lg border border-slate-700 px-3 py-2">
              <p className="font-semibold">{ticket.ticket_id}</p>
              <p className="text-sm text-slate-300">Проверка {ticket.session_id} · {ticket.anomaly_type}</p>
              <p className="text-sm text-slate-300">{urgencyLabel[ticket.urgency]} срочность</p>
            </li>
          ))}
        </ul>
      ) : !pending && !failed && <p className="text-sm text-slate-300">У машины пока нет заявок.</p>}
    </section>
  )
}
