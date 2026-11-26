import type { SessionTicket, TicketReview } from '../../../application/tickets'
import type { CitationTarget } from '../../../domain/chat'
import { canSendTicket, ticketSourcePages, unknownTicketMessage, urgencyLabel } from '../../../domain/ticket'
import type { Urgency } from '../../../domain/ticket'
import { SourceChips } from './CitationChip'

export function TicketConfirmCard({ review, anomalyTitle, changeUrgency, confirm, openPage }: {
  review: TicketReview
  anomalyTitle: string | null
  changeUrgency: SessionTicket['changeUrgency']
  confirm: SessionTicket['confirm']
  openPage: (target: CitationTarget) => void
}) {
  const { draft, pending, message, urgencySaved } = review
  const { vehicle_id, session_id, anomaly_type, conclusion, operations, spare_parts, references } = draft.payload
  const failed = draft.state === 'failed'
  const sending = pending === 'confirm' || draft.state === 'sending'
  const canSend = canSendTicket(draft.state)
  const sources = ticketSourcePages(references)
  const details = [
    ['Машина', vehicle_id],
    ['Проверка', session_id],
    ['Неисправность', anomalyTitle ? `${anomaly_type} · ${anomalyTitle}` : anomaly_type],
    ['Заключение', conclusion],
  ]

  return (
    <section className="panel grid min-w-0 gap-4 wrap-anywhere" aria-labelledby="ticket-title">
      <h3 id="ticket-title" className="text-lg font-semibold">Карточка заявки</h3>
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
          disabled={!!pending || (!canSend && !failed)}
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
      <div className="grid gap-2 border-t border-slate-700 pt-4">
        {draft.state === 'unknown' && (
          <p role="alert" className="rounded-lg border border-amber-700 bg-amber-950/55 px-3 py-2 text-amber-100">
            {unknownTicketMessage}
          </p>
        )}
        {(failed || (message && canSend)) && (
          <p role="alert" className="rounded-lg border border-red-800 bg-red-950/40 px-3 py-2 text-red-200">
            {message || 'Не удалось отправить заявку.'}
          </p>
        )}
        {failed && (
          <button type="button" className="secondary-button w-full" disabled={!!pending} onClick={() => void changeUrgency(draft.urgency)}>
            Подготовить к повторной отправке
          </button>
        )}
        {draft.state === 'created' && <p role="status">Заявка создана. Номер указан в истории машины.</p>}
        {sending && <p role="status" className="text-sm text-slate-300">Отправляю заявку в ТОиР…</p>}
        {(canSend || sending) && (
          <button type="button" className="primary-button w-full" disabled={!!pending || sending} onClick={() => void confirm()}>
            Подтвердить и отправить в ТОиР
          </button>
        )}
      </div>
    </section>
  )
}
