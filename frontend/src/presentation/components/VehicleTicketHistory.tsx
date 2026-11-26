import { useId } from 'react'
import { urgencyLabel } from '../../domain/ticket'
import type { TicketReceipt, TicketSummary } from '../../domain/ticket'

const dateTime = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })
const stateLabel: Record<TicketSummary['state'], string> = { created: 'Создана' }

export function VehicleTicketHistory({ tickets }: { tickets: (TicketSummary | TicketReceipt)[] }) {
  const titleId = useId()

  return (
    <section className="panel @container grid min-w-0 gap-3 wrap-anywhere" aria-labelledby={titleId}>
      <h2 id={titleId} className="text-lg font-semibold">Заявки в ТОиР</h2>
      {tickets.length > 0 ? (
        <ul className="grid min-w-0 gap-2 @xl:grid-cols-2 @4xl:grid-cols-3">
          {tickets.map((ticket) => (
            <li key={ticket.ticket_id} className="grid min-w-0 gap-1 rounded-lg border border-slate-700 p-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <p className="font-semibold">{ticket.ticket_id}</p>
                <p className="text-sm text-emerald-200">{stateLabel['state' in ticket ? ticket.state : 'created']}</p>
              </div>
              <p className="text-sm text-slate-300">Проверка {ticket.session_id} · {ticket.anomaly_type}</p>
              <p className="text-sm text-slate-300">{urgencyLabel[ticket.urgency]} срочность</p>
              {'created_at' in ticket && (
                <p className="text-sm text-slate-300">
                  <time dateTime={ticket.created_at}>{dateTime.format(new Date(ticket.created_at))}</time> · {ticket.created_by}
                </p>
              )}
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-slate-300">У машины пока нет заявок.</p>}
    </section>
  )
}
