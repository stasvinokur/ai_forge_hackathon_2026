import type { SessionTicket, TicketReview } from '../../../application/tickets'
import type { CitationTarget } from '../../../domain/chat'
import { canSendTicket, unknownTicketMessage, urgencyLabel } from '../../../domain/ticket'
import type { Urgency } from '../../../domain/ticket'
import { SourceChips } from './CitationChip'

export function TicketConfirmCard({ review, anomalyTitle, ticketAllowed, busy, changeUrgency, confirm, refresh, openPage }: {
  review: TicketReview
  anomalyTitle: string | null
  ticketAllowed: boolean
  busy: boolean
  changeUrgency: SessionTicket['changeUrgency']
  confirm: SessionTicket['confirm']
  refresh: () => void
  openPage: (target: CitationTarget) => void
}) {
  const { draft, pending, message, urgencySaved } = review
  const { vehicle_id, session_id, anomaly_type, conclusion, operations, spare_parts } = draft.payload
  const failed = draft.state === 'failed'
  const failureDetail = message || draft.message
  const failureMessage = failureDetail && !/[a-z]/iu.test(failureDetail) ? failureDetail : 'Не удалось отправить заявку.'
  const sending = pending === 'confirm' || draft.state === 'sending'
  const canSend = ticketAllowed && canSendTicket(draft.state)
  const sources = draft.references_ui.map(({ manual, ...page }) => ({ ...page, designation: manual }))
  const details = [
    ['Машина', vehicle_id],
    ['Проверка', session_id],
    ['Неисправность', anomalyTitle ? `${anomaly_type} · ${anomalyTitle}` : anomaly_type],
    ['Заключение', conclusion],
  ]

  return (
    <section className="panel grid min-w-0 gap-4 wrap-anywhere" aria-labelledby="ticket-title">
      <h3 id="ticket-title" className="text-lg font-semibold">Карточка заявки</h3>
      {draft.state === 'created' && (
        <p role="status" className="text-emerald-200">
          {draft.ticket_id ? `Заявка ${draft.ticket_id} создана` : 'Заявка создана. Номер указан в истории машины.'}
        </p>
      )}
      <dl className="grid gap-2">
        {details.map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-slate-300">{label}</dt>
            <dd className="whitespace-pre-line">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="grid min-w-0 gap-1.5">
        <label htmlFor="ticket-urgency" className="font-semibold">Срочность</label>
        <select
          id="ticket-urgency"
          className="field min-w-0 disabled:opacity-60"
          value={draft.urgency}
          disabled={busy || !!pending || (!canSend && !(ticketAllowed && failed))}
          aria-describedby="ticket-urgency-reason"
          onChange={(event) => void changeUrgency(event.target.value as Urgency)}
        >
          {Object.entries(urgencyLabel).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <p id="ticket-urgency-reason" className="text-sm text-slate-300">
          Рекомендованная срочность — {urgencyLabel[draft.recommended_urgency].toLowerCase()}. {draft.urgency_reason}
        </p>
        {pending === 'urgency' && <p role="status" className="text-sm text-slate-300">Сохраняю карточку…</p>}
        {urgencySaved && !pending && <p role="status" className="text-sm text-slate-200">Срочность изменена. Проверьте и подтвердите заявку.</p>}
      </div>
      <section className="grid gap-1.5" aria-labelledby="ticket-operations">
        <h4 id="ticket-operations" className="font-semibold">Работы</h4>
        <ol className="list-decimal space-y-1 pl-6">
          {operations.map((operation, index) => <li key={index}>{operation}</li>)}
        </ol>
      </section>
      <section className="grid gap-1.5" aria-labelledby="ticket-parts">
        <h4 id="ticket-parts" className="font-semibold">Запчасти</h4>
        {spare_parts.length ? (
          <ul className="list-disc space-y-1 pl-6">
            {spare_parts.map((part, index) => <li key={index}>{part}</li>)}
          </ul>
        ) : <p className="text-slate-300">По руководству не требуются / уточнить при дефектовке</p>}
      </section>
      {sources.length > 0 && (
        <section className="grid min-w-0 gap-1.5" aria-labelledby="ticket-sources">
          <h4 id="ticket-sources" className="font-semibold">Источники</h4>
          <SourceChips citations={sources} open={openPage} label="Источники заявки" />
        </section>
      )}
      <div className="grid gap-2 border-t border-slate-700 pt-4 empty:hidden">
        {draft.state === 'unknown' && (
          <p role="alert" className="rounded-lg border border-amber-700 bg-amber-950/55 px-3 py-2 text-amber-100">
            {unknownTicketMessage}
          </p>
        )}
        {(failed || message) && (
          <p role="alert" className="rounded-lg border border-red-800 bg-red-950/40 px-3 py-2 text-red-200">
            {failureMessage}
          </p>
        )}
        {ticketAllowed && failed && (
          <button type="button" className="secondary-button w-full" disabled={busy || !!pending} onClick={() => void changeUrgency(draft.urgency)}>
            Подготовить к повторной отправке
          </button>
        )}
        {sending && <p role="status" className="text-sm text-slate-300">Отправляю заявку в ТОиР…</p>}
        {pending === 'status' && <p role="status" className="text-sm text-slate-300">Уточняю статус заявки…</p>}
        {(draft.state === 'sending' || draft.state === 'unknown') && (
          <button type="button" className="secondary-button w-full" disabled={busy} onClick={refresh}>Проверить статус заявки</button>
        )}
        {(canSend || pending === 'confirm') && (
          <button type="button" className="primary-button w-full" disabled={busy || !!pending || sending} onClick={() => void confirm()}>
            Подтвердить и отправить в ТОиР
          </button>
        )}
      </div>
    </section>
  )
}
