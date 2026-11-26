import { useId } from 'react'
import { unknownTicketMessage, urgencyLabel } from '../../domain/ticket'
import type { TicketReceipt, TicketSummary } from '../../domain/ticket'
import { Panel } from './Panel'
import { StatusPill } from './StatusPill'

const dateTime = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })

export function VehicleTicketHistory({ tickets, reconciliationStatus }: {
  tickets: (TicketSummary | TicketReceipt)[]
  reconciliationStatus?: 'loading' | 'unavailable' | 'required'
}) {
  const titleId = useId()

  return (
    <Panel as="section" className="@container grid gap-3 wrap-anywhere" aria-labelledby={titleId}>
      <h2 id={titleId} className="display-heading text-base font-semibold">Заявки в ТОиР</h2>
      {reconciliationStatus === 'loading' && <p role="status" className="text-sm text-muted">Загружаем статус отправки…</p>}
      {reconciliationStatus === 'unavailable' && <p className="text-sm text-warn-text">Статус отправки недоступен.</p>}
      {reconciliationStatus === 'required' && <p className="text-sm text-warn-text">{unknownTicketMessage}</p>}
      {tickets.length > 0 && (
        <ul className="grid min-w-0 gap-2 @xl:grid-cols-2 @4xl:grid-cols-3">
          {tickets.map((ticket) => (
            <li key={ticket.ticket_id} className="grid min-w-0 gap-1.5 rounded-2xl border border-line bg-inset p-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <p className="font-mono font-bold text-info-text">{ticket.ticket_id}</p>
                <StatusPill tone="ok">Создана</StatusPill>
              </div>
              <p className="text-sm text-text-2">Проверка {ticket.session_id} · {ticket.anomaly_type}</p>
              <p className="text-sm text-muted">{urgencyLabel[ticket.urgency]} срочность</p>
              {'created_at' in ticket && (
                <p className="text-sm text-muted">
                  <time dateTime={ticket.created_at}>{dateTime.format(new Date(ticket.created_at))}</time> · {ticket.created_by}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
      {!tickets.length && !reconciliationStatus && (
        <p className="text-sm text-muted">У машины пока нет заявок.</p>
      )}
    </Panel>
  )
}
