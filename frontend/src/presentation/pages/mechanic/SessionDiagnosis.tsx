import { useState } from 'react'
import { diagnosisMessage, ticketMessage, useDiagnosis } from '../../../application/diagnosis'
import type { MechanicApi } from '../../../application/ports'
import type { SessionTicket } from '../../../application/tickets'
import type { CitationTarget } from '../../../domain/chat'
import { canConfirmInspection, canRequestTicket } from '../../../domain/diagnosis'
import type { VehicleCheck } from '../../../domain/vehicle'
import { ChatThread } from './ChatThread'
import { PdfPageModal } from './PdfPageModal'
import { QuickQuestions } from './QuickQuestions'
import { TicketConfirmCard } from './TicketConfirmCard'
import { InjectionBanner, VerdictCard } from './VerdictCard'

export function SessionDiagnosis({ api, vehicleId, check, engine, ticket }: {
  api: MechanicApi; vehicleId: string; check: VehicleCheck; engine: string; ticket: SessionTicket
}) {
  const diagnosis = useDiagnosis(api, vehicleId, check.session_id, ticket.receiveDraft)
  const { verdict, history, turns, tool, busy, inspectionError } = diagnosis
  const { review, receipt } = ticket
  const [page, setPage] = useState<CitationTarget>()
  const disabled = !history || !!busy
  const runningChat = busy && busy !== 'inspection'
  const lastTurn = turns.at(-1)
  const status = runningChat && !lastTurn?.error ? (
    tool ? `${tool}…` : !lastTurn?.answer && !lastTurn?.text ? 'Готовлю ответ…' : undefined
  ) : undefined

  return (
    <>
      <button className="primary-button w-full" disabled={disabled} onClick={diagnosis.diagnose}>
        {diagnosisMessage}
      </button>
      <div className="grid min-w-0 gap-3 empty:hidden" aria-live="polite">
        {verdict && <VerdictCard verdict={verdict} />}
      </div>
      {diagnosis.injectionWarning && <InjectionBanner />}
      {verdict && canConfirmInspection(verdict) && (
        <button className="secondary-button w-full" disabled={!!busy} onClick={diagnosis.confirmInspection}>
          {busy === 'inspection' ? 'Подтверждаем осмотр…' : 'Осмотр подтвердил дефект'}
        </button>
      )}
      {verdict?.color === 'yellow_preliminary' && verdict.inspection_confirmed && (
        <p role="status" className="text-sm text-slate-200">Дефект подтверждён осмотром.</p>
      )}
      {verdict && canRequestTicket(verdict) && !review && !receipt && (
        <button className="secondary-button w-full" disabled={!!busy} onClick={diagnosis.requestDraft}>
          {ticketMessage}
        </button>
      )}
      {inspectionError && <p role="alert" className="rounded-lg border border-red-800 px-4 py-3 text-red-200 wrap-anywhere">{inspectionError}</p>}
      <QuickQuestions disabled={disabled} ask={diagnosis.ask} />
      <ChatThread engine={engine} history={history} turns={turns} status={status} disabled={disabled} ask={diagnosis.ask} openPage={setPage}>
        {receipt ? (
          <p role="status" className="panel border-emerald-800 text-emerald-200 wrap-anywhere">Заявка {receipt.ticket_id} создана</p>
        ) : review && (
          <TicketConfirmCard
            review={review}
            anomalyTitle={verdict?.anomaly_title ?? check.anomaly_title}
            changeUrgency={ticket.changeUrgency}
            confirm={ticket.confirm}
            openPage={setPage}
          />
        )}
      </ChatThread>
      {page && <PdfPageModal api={api} target={page} close={() => setPage(undefined)} />}
    </>
  )
}
