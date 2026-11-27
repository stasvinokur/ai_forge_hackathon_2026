import type { MechanicApi } from '../../../application/ports'
import type { SessionTicket, TicketReview } from '../../../application/tickets'
import type { CitationTarget } from '../../../domain/chat'
import { canEditTicketParts, canSendTicket, unknownTicketMessage, urgencyLabel, urgencyMeaning } from '../../../domain/ticket'
import type { Urgency } from '../../../domain/ticket'
import { Button } from '../../components/Button'
import { IconCheck, IconDoc } from '../../components/icons'
import { Panel } from '../../components/Panel'
import { PartOfferSearch } from '../../components/PartOfferSearch'
import { SectionLabel } from '../../components/SectionLabel'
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

export function TicketStamp({ ticketId }: { ticketId: string | null }) {
  return (
    <div role="status" className="grid justify-items-center overflow-clip px-3 py-7">
      <p className="sr-only">{ticketId ? `Заявка ${ticketId} создана` : 'Заявка создана. Номер указан в истории машины.'}</p>
      <div aria-hidden="true" className="grid max-w-full -rotate-12 animate-stamp gap-1 rounded-lg border-4 border-double border-stamp px-3 py-2 text-center font-extrabold text-stamp">
        <span className="text-[11px] tracking-[.12em]">ПРИНЯТО ТОиР</span>
        {ticketId && <span className="font-display text-lg leading-tight">{ticketId}</span>}
      </div>
    </div>
  )
}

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
  const localizedFailure = message ? /[а-яё]/iu.test(message) : draft.message && !/[a-z]/iu.test(draft.message)
  const failureMessage = localizedFailure ? failureDetail : 'Не удалось отправить заявку.'
  const sending = pending === 'confirm' || draft.state === 'sending'
  const canSend = ticketAllowed && canSendTicket(draft.state)
  const editingDisabled = busy || !!pending || (!canSend && !(ticketAllowed && failed))
  const partsDisabled = editingDisabled || !canEditTicketParts(draft.state)
  const sources = draft.references_ui.map(({ manual, ...page }) => ({ ...page, designation: manual }))
  return (
    <section className="grid min-w-0 gap-3 wrap-anywhere" aria-label="Карточка заявки">
      <Panel as="article" tone="paper" className="relative grid gap-4">
        <div aria-hidden="true" className="pointer-events-none absolute inset-x-3 -top-px h-2 bg-[radial-gradient(circle_at_7px_0,var(--color-bg)_4px,transparent_4.5px)] bg-size-[14px_8px]" />
        <header className="flex flex-wrap items-start justify-between gap-2 pt-1">
          <div className="grid gap-1">
            <SectionLabel tone="paper">Заявка в ТОиР</SectionLabel>
            <h3 className="display-heading text-lg leading-snug font-bold">Заявка на ремонт</h3>
          </div>
          <p className="font-mono text-xs font-bold text-paper-muted">ред. {draft.revision}</p>
        </header>
        {draft.state === 'created' && <TicketStamp ticketId={draft.ticket_id ?? null} />}
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2 rounded-2xl border border-paper-line bg-paper-2 p-3">
          <div>
            <dt><SectionLabel tone="paper">Машина</SectionLabel></dt>
            <dd className="font-mono text-sm font-bold">{vehicle_id}</dd>
          </div>
          <div>
            <dt><SectionLabel tone="paper">Проверка</SectionLabel></dt>
            <dd className="font-mono text-sm font-bold">{session_id}</dd>
          </div>
          <div className="col-span-full border-t border-paper-line pt-2">
            <dt><SectionLabel tone="paper">Неисправность</SectionLabel></dt>
            <dd className="font-mono text-sm font-bold">{anomalyTitle ? `${anomaly_type} · ${anomalyTitle}` : anomaly_type}</dd>
          </div>
          <div className="col-span-full">
            <dt><SectionLabel tone="paper">Заключение</SectionLabel></dt>
            <dd className="whitespace-pre-line">{conclusion}</dd>
          </div>
        </dl>
        <fieldset className="grid min-w-0 gap-1.5" aria-describedby="ticket-urgency-meaning ticket-urgency-reason">
          <legend className="mb-1.5"><SectionLabel tone="paper">Срочность</SectionLabel></legend>
          <div className="grid grid-cols-3 gap-1 rounded-2xl border border-paper-line bg-paper-2 p-1">
            {(Object.entries(urgencyLabel) as [Urgency, string][]).map(([value, label]) => (
              <label key={value} className="relative min-w-0">
                <input
                  type="radio" name="ticket-urgency" value={value}
                  className="peer absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-default"
                  checked={draft.urgency === value} disabled={editingDisabled}
                  onChange={() => void changeUrgency(value)}
                />
                <span className={`pointer-events-none grid min-h-11 content-center gap-0.5 rounded-xl px-1 py-1 text-center text-xs font-extrabold peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-paper-ink sm:text-sm ${value === 'high' ? 'peer-checked:bg-stamp peer-checked:text-paper-2' : 'peer-checked:bg-paper-ink peer-checked:text-paper-2'}`}>
                  {label}
                  {value === draft.recommended_urgency && <span aria-hidden="true" className="text-[10px]">Рекомендована</span>}
                </span>
              </label>
            ))}
          </div>
          <p id="ticket-urgency-meaning" className="text-sm font-bold">{urgencyMeaning[draft.urgency]}</p>
          <p id="ticket-urgency-reason" className="text-sm text-paper-muted">
            Рекомендованная срочность — {urgencyLabel[draft.recommended_urgency].toLowerCase()}. {draft.urgency_reason}
          </p>
          {pending === 'urgency' && <p role="status" className="text-sm text-paper-muted">Сохраняю карточку…</p>}
          {urgencySaved && !pending && <p role="status" className="text-sm">Срочность изменена. Проверьте и подтвердите заявку.</p>}
        </fieldset>
        <section className="grid gap-1.5 border-t border-paper-line pt-3" aria-labelledby="ticket-operations">
          <h4 id="ticket-operations"><SectionLabel tone="paper">Ремонтные работы</SectionLabel></h4>
          <ol className="list-decimal space-y-1 pl-5 marker:font-mono marker:font-bold marker:text-paper-muted">
            {operations.map((operation, index) => <li key={index}>{operation}</li>)}
          </ol>
        </section>
        <section className="grid gap-1.5 border-t border-paper-line pt-3" aria-labelledby="ticket-parts">
          <h4 id="ticket-parts"><SectionLabel tone="paper">Запчасти по руководству</SectionLabel></h4>
          {draft.parts_ui.length ? (
            <>
              {canEditTicketParts(draft.state) && draft.parts_ui.some(({ condition }) => condition) && (
                <p className="text-sm text-paper-muted">Отметьте детали, подходящие к исполнению узла на этой машине</p>
              )}
              <ul className="grid gap-2">
                {draft.parts_ui.map(({ designation, name, qty, doc_id, pdf_page, from_kit, selected, condition }) => {
                  const manual = sources.find((source) => source.doc_id === doc_id)?.designation
                    ?? manualDesignations.get(doc_id) ?? doc_id
                  return (
                    <li key={designation} className="grid min-w-0 gap-2 rounded-2xl border border-paper-line bg-paper-2 p-2.5">
                      <label className="flex min-h-11 min-w-11 items-start gap-2.5 has-enabled:cursor-pointer">
                        <span className="relative grid size-11 shrink-0 place-items-center">
                          <input
                            type="checkbox"
                            className="peer absolute inset-0 size-full cursor-pointer appearance-none rounded-xl border border-paper-muted bg-paper checked:border-paper-ink checked:bg-paper-ink focus-visible:outline-paper-ink disabled:cursor-default"
                            checked={selected}
                            disabled={partsDisabled}
                            onChange={() => void togglePart(designation)}
                          />
                          <IconCheck size={24} className="pointer-events-none relative invisible text-paper-2 peer-checked:visible" />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex flex-wrap items-baseline gap-x-2">
                            <span className="font-mono font-medium">{designation}</span>
                            {name && <span>{name}</span>}
                          </span>
                          {condition && <span className="block text-xs text-paper-muted">Условие: {condition}</span>}
                          {from_kit && <span className="block text-xs text-paper-muted">по руководству для этого кода</span>}
                        </span>
                        <span className="shrink-0 font-mono text-sm">× {qty}</span>
                      </label>
                      <div className="flex min-w-0 flex-wrap gap-2">
                        <CitationChip target={{ citation: { doc_id, pdf_page, designation: manual }, highlight: designation }} open={openPage} tone="paper" />
                        <PartOfferSearch api={api} designation={designation} tone="paper" />
                      </div>
                    </li>
                  )
                })}
              </ul>
              <p className="text-sm text-paper-muted">
                Снимите лишние детали до подтверждения заявки. В ТОиР уйдут только отмеченные обозначения.
              </p>
            </>
          ) : <p className="text-paper-muted">По руководству не требуются / уточнить при дефектовке</p>}
          {pending === 'parts' && <p role="status" className="text-sm text-paper-muted">Сохраняю список запчастей…</p>}
        </section>
        {sources.length > 0 && (
          <section className="grid min-w-0 gap-1.5 border-t border-paper-line pt-3" aria-labelledby="ticket-sources">
            <h4 id="ticket-sources"><SectionLabel tone="paper">Источники</SectionLabel></h4>
            <SourceChips targets={sources.map((citation) => ({ citation }))} open={openPage} tone="paper" label="Источники заявки" />
          </section>
        )}
      </Panel>
      <div className="grid gap-2 empty:hidden">
        {draft.state === 'unknown' && (
          <p role="alert" className="rounded-xl border border-warn-line bg-warn-bg px-4 py-3 text-warn-text">
            {unknownTicketMessage}
          </p>
        )}
        {(failed || message) && (
          <p role="alert" className="rounded-xl border border-danger-line bg-danger-deep px-4 py-3 text-danger-text">
            {failureMessage}
          </p>
        )}
        {ticketAllowed && failed && (
          <Button variant="outline" className="w-full" disabled={busy || !!pending} onClick={() => void changeUrgency(draft.urgency)}>
            Подготовить к повторной отправке
          </Button>
        )}
        {sending && <p role="status" className="rounded-xl border border-info-line bg-info-bg px-4 py-3 text-sm text-info-text">Отправляю заявку в ТОиР…</p>}
        {pending === 'status' && <p role="status" className="rounded-xl border border-info-line bg-info-bg px-4 py-3 text-sm text-info-text">Уточняю статус заявки…</p>}
        {(draft.state === 'sending' || draft.state === 'unknown') && (
          <Button variant="outline" className="w-full" disabled={busy} onClick={refresh}>Проверить статус заявки</Button>
        )}
        {(canSend || pending === 'confirm') && (
          <Button size="lg" className="w-full" disabled={busy || !!pending || sending} onClick={() => void confirm()}>
            <IconDoc className="shrink-0" /> Подтвердить и отправить в ТОиР
          </Button>
        )}
      </div>
    </section>
  )
}
