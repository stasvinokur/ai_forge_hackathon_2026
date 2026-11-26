import { useState } from 'react'
import { diagnosisMessage, ticketMessage, useDiagnosis } from '../../../application/diagnosis'
import type { MechanicApi } from '../../../application/ports'
import type { SpeechInput } from '../../../application/speechInput'
import type { SessionTicket } from '../../../application/tickets'
import type { CitationTarget } from '../../../domain/chat'
import { canConfirmInspection } from '../../../domain/diagnosis'
import type { VehicleCheck } from '../../../domain/vehicle'
import { ChatThread } from './ChatThread'
import { PdfPageModal } from './PdfPageModal'
import { QuickQuestions } from './QuickQuestions'
import { TicketConfirmCard } from './TicketConfirmCard'
import { InjectionBanner, VerdictCard } from './VerdictCard'

export function SessionDiagnosis({ api, vehicleId, check, engine, ticket, speechInput, visible }: {
  api: MechanicApi; vehicleId: string; check: VehicleCheck; engine: string; ticket: SessionTicket
  speechInput: SpeechInput; visible: boolean
}) {
  const diagnosis = useDiagnosis(api, vehicleId, check.session_id, ticket.receiveDraft)
  const { state, stateError, history, turns, tool, busy, inspectionError } = diagnosis
  const verdict = state?.verdict
  const { review, receipt } = ticket
  const [page, setPage] = useState<CitationTarget>()
  const disabled = !history || !state || !!busy || !!review?.pending
  const runningChat = busy && busy !== 'inspection' && busy !== 'state'
  const lastTurn = turns.at(-1)
  const status = runningChat && !lastTurn?.error ? (
    tool ? `${tool}…` : !lastTurn?.answer && !lastTurn?.text ? 'Готовлю ответ…' : undefined
  ) : undefined

  return (
    <>
      <button className="primary-button w-full" disabled={disabled} onClick={diagnosis.diagnose}>
        {diagnosisMessage}
      </button>
      {!state && !stateError && <p role="status" className="text-sm text-slate-300">Загружаем состояние проверки…</p>}
      {stateError && (
        <div className="panel grid gap-2">
          <p role="alert" className="text-red-200">{stateError}</p>
          <button className="secondary-button" disabled={!!busy} onClick={diagnosis.refreshState}>Обновить состояние проверки</button>
        </div>
      )}
      <div className="grid min-w-0 gap-3 empty:hidden" aria-live="polite">
        {verdict && <VerdictCard verdict={verdict} blockReason={state.ticket_block_reason} />}
      </div>
      {state?.injection_detected && <InjectionBanner />}
      {!stateError && canConfirmInspection(state) && (
        <button className="secondary-button w-full" disabled={!!busy || !!review?.pending} onClick={diagnosis.confirmInspection}>
          {busy === 'inspection' ? 'Подтверждаем осмотр…' : 'Осмотр подтвердил дефект'}
        </button>
      )}
      {state?.inspection_confirmed && (
        <p role="status" className="text-sm text-slate-200">Дефект подтверждён осмотром.</p>
      )}
      {verdict && state.ticket_allowed && !stateError && !review && !receipt && (
        <button className="secondary-button w-full" disabled={disabled} onClick={diagnosis.requestDraft}>
          {ticketMessage}
        </button>
      )}
      {verdict && !state.ticket_allowed && state.ticket_block_reason && (
        <p className="text-sm text-slate-300">{state.ticket_block_reason}</p>
      )}
      {inspectionError && <p role="alert" className="rounded-lg border border-red-800 px-4 py-3 text-red-200 wrap-anywhere">{inspectionError}</p>}
      <QuickQuestions disabled={disabled} ask={diagnosis.ask} />
      <ChatThread
        engine={engine}
        history={history}
        turns={turns}
        status={status}
        disabled={disabled}
        ask={diagnosis.ask}
        openPage={setPage}
        speechInput={speechInput}
        visible={visible}
      >
        {review ? (
          <TicketConfirmCard
            api={api}
            review={review}
            anomalyTitle={verdict?.anomaly_title ?? check.anomaly_title}
            ticketAllowed={!!state?.ticket_allowed && !stateError && !receipt}
            busy={!!busy}
            changeUrgency={ticket.changeUrgency}
            togglePart={ticket.togglePart}
            confirm={ticket.confirm}
            refresh={diagnosis.refreshState}
            openPage={setPage}
          />
        ) : receipt && (
          <p role="status" className="panel border-emerald-800 text-emerald-200 wrap-anywhere">Заявка {receipt.ticket_id} создана</p>
        )}
      </ChatThread>
      {page && <PdfPageModal api={api} target={page} close={() => setPage(undefined)} />}
    </>
  )
}
