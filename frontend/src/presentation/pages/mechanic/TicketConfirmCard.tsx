import type { MechanicApi } from '../../../application/ports'
import type { SessionTicket, TicketReview } from '../../../application/tickets'
import type { CitationTarget } from '../../../domain/chat'
import { canEditTicketParts, canSendTicket, unknownTicketMessage, urgencyLabel } from '../../../domain/ticket'
import type { Urgency } from '../../../domain/ticket'
import { PartOfferSearch } from '../../components/PartOfferSearch'
import { CitationChip, SourceChips } from './CitationChip'

// После снятия детали её страница может исчезнуть из references_ui. Обозначения из config/manuals.yaml.
const manualDesignations = new Map([
  ['yamz236_re', '236-3902150-Б РЭ'],
  ['yamz236_rk', '236.01.01 РК'],
  ['yamz536_re', '536.3902150 РЭ'],
  ['yamz536_rk', '536.01.02 РК'],
  ['zmz5234_rk', 'Двигатели ЗМЗ-5234.10 со сцеплением. Руководство по ремонту'],
  ['zmz409_rk', 'Руководство по эксплуатации, техническому обслуживанию и ремонту двигателей ЗМЗ-40904.10 и ЗМЗ-40905.10'],
])

export function TicketConfirmCard({ api, review, anomalyTitle, ticketAllowed, busy, changeUrgency, togglePart, confirm, refresh, openPage }: {
  api: MechanicApi
  review: TicketReview
  anomalyTitle: string | null
  ticketAllowed: boolean
  busy: boolean
  changeUrgency: SessionTicket['changeUrgency']
  togglePart: SessionTicket['togglePart']
  confirm: SessionTicket['confirm']
  refresh: () => void
  openPage: (target: CitationTarget) => void
}) {
  const { draft, pending, message, urgencySaved } = review
  const { vehicle_id, session_id, anomaly_type, conclusion, operations } = draft.payload
  const failed = draft.state === 'failed'
  const failureDetail = message || draft.message
  const failureMessage = failureDetail && !/[a-z]/iu.test(failureDetail) ? failureDetail : 'Не удалось отправить заявку.'
  const sending = pending === 'confirm' || draft.state === 'sending'
  const canSend = ticketAllowed && canSendTicket(draft.state)
  const editingDisabled = busy || !!pending || (!canSend && !(ticketAllowed && failed))
  const partsDisabled = editingDisabled || !canEditTicketParts(draft.state)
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
          disabled={editingDisabled}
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
        <h4 id="ticket-parts" className="font-semibold">Запчасти по руководству</h4>
        {draft.parts_ui.length ? (
          <>
            {canEditTicketParts(draft.state) && draft.parts_ui.some(({ condition }) => condition) && (
              <p className="text-sm text-slate-300">Отметьте детали, подходящие к исполнению узла на этой машине</p>
            )}
            <ul className="grid gap-2">
              {draft.parts_ui.map(({ designation, name, qty, doc_id, pdf_page, from_kit, selected, condition }) => {
                const manual = sources.find((source) => source.doc_id === doc_id)?.designation
                  ?? manualDesignations.get(doc_id) ?? doc_id
                return (
                  <li key={designation} className="grid min-w-0 gap-1.5 rounded-lg border border-slate-700 p-2">
                    <label className="flex min-h-11 min-w-11 items-center gap-3 rounded-md px-2 py-1 has-enabled:cursor-pointer has-enabled:hover:bg-slate-700/50">
                      <input
                        type="checkbox"
                        className="size-6 shrink-0 accent-amber-400"
                        checked={selected}
                        disabled={partsDisabled}
                        onChange={() => void togglePart(designation)}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-baseline gap-x-2">
                          <span className="font-mono font-medium">{designation}</span>
                          {name && <span>{name}</span>}
                        </span>
                        {condition && <span className="block text-xs text-slate-300">Условие: {condition}</span>}
                        {from_kit && <span className="block text-xs text-slate-300">по руководству для этого кода</span>}
                      </span>
                      <span className="shrink-0 tabular-nums">× {qty}</span>
                    </label>
                    <div className="min-w-0 pl-11">
                      <CitationChip target={{ citation: { doc_id, pdf_page, designation: manual }, highlight: designation }} open={openPage} />
                    </div>
                    <PartOfferSearch api={api} designation={designation} />
                  </li>
                )
              })}
            </ul>
            <p className="text-sm text-slate-300">
              Снимите лишние детали до подтверждения заявки. В ТОиР уйдут только отмеченные обозначения.
            </p>
          </>
        ) : <p className="text-slate-300">По руководству не требуются / уточнить при дефектовке</p>}
        {pending === 'parts' && <p role="status" className="text-sm text-slate-300">Сохраняю список запчастей…</p>}
      </section>
      {sources.length > 0 && (
        <section className="grid min-w-0 gap-1.5" aria-labelledby="ticket-sources">
          <h4 id="ticket-sources" className="font-semibold">Источники</h4>
          <SourceChips targets={sources.map((citation) => ({ citation }))} open={openPage} label="Источники заявки" />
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
