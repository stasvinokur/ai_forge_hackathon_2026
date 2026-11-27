import { useState } from 'react'
import { diagnosisMessage, rebuildTicketMessage, ticketMessage, useDiagnosis } from '../../../application/diagnosis'
import type { MechanicApi } from '../../../application/ports'
import type { SpeechInput } from '../../../application/speechInput'
import type { SessionTicket } from '../../../application/tickets'
import type { CitationTarget } from '../../../domain/chat'
import { canConfirmInspection } from '../../../domain/diagnosis'
import type { VehicleCheck, VehicleTrend } from '../../../domain/vehicle'
import { Button } from '../../components/Button'
import { IconDoc } from '../../components/icons'
import { Panel } from '../../components/Panel'
import { ChatThread } from './ChatThread'
import { PdfPageModal } from './PdfPageModal'
import { QuickQuestions } from './QuickQuestions'
import { TicketConfirmCard, TicketStamp } from './TicketConfirmCard'
import { InjectionBanner, VerdictCard } from './VerdictCard'

export function SessionDiagnosis({ api, vehicleId, check, sessions, trend, engine, ticket, speechInput, visible }: {
  api: MechanicApi; vehicleId: string; check: VehicleCheck; engine: string; ticket: SessionTicket
  sessions: VehicleCheck[]; trend?: VehicleTrend
  speechInput: SpeechInput; visible: boolean
}) {
  const diagnosis = useDiagnosis(api, vehicleId, check.session_id, ticket.receiveDraft)
  const { state, stateError, history, turns, busy, inspectionError } = diagnosis
  const verdict = state?.verdict
  const { receipt } = ticket
  const review = ticket.review?.draft.draft_id === state?.obsolete_draft_id ? undefined : ticket.review
  const [page, setPage] = useState<CitationTarget>()
  const disabled = !history || !state || !!busy || !!review?.pending
  const runningChat = busy && busy !== 'inspection' && busy !== 'state'
  return (
    <>
      <ChatThread
        engine={engine}
        history={history}
        turns={turns}
        running={Boolean(runningChat)}
        disabled={disabled}
        ask={diagnosis.ask}
        openPage={setPage}
        speechInput={speechInput}
        visible={visible}
        overview={(
          <>
            {!state && !stateError && <p role="status" className="text-sm text-muted">Загружаем состояние проверки…</p>}
            {stateError && (
              <Panel className="grid gap-2">
                <p role="alert" className="text-danger-text">{stateError}</p>
                <Button variant="outline" disabled={!!busy} onClick={diagnosis.refreshState}>Обновить состояние проверки</Button>
              </Panel>
            )}
            {state?.injection_detected && <InjectionBanner />}
            <div className="min-w-0 empty:hidden" aria-live="polite">
              {verdict && <VerdictCard verdict={verdict} blockReason={state.ticket_block_reason} check={check} sessions={sessions} trend={trend} />}
            </div>
            <Button variant={verdict ? 'outline' : 'primary'} className="w-full" disabled={disabled} onClick={diagnosis.diagnose}>
              {diagnosisMessage}
            </Button>
            {!stateError && canConfirmInspection(state) && (
              <Button variant="outline" className="w-full" disabled={!!busy || !!review?.pending} onClick={diagnosis.confirmInspection}>
                {busy === 'inspection' ? 'Подтверждаем осмотр…' : 'Осмотр подтвердил дефект'}
              </Button>
            )}
            {state?.inspection_confirmed && (
              <p role="status" className="text-sm text-ok-text">Дефект подтверждён осмотром.</p>
            )}
            {verdict && !state.ticket_allowed && state.ticket_block_reason && (
              <p className="text-sm text-muted">{state.ticket_block_reason}</p>
            )}
            {inspectionError && <p role="alert" className="rounded-xl border border-danger-line bg-danger-deep px-4 py-3 text-danger-text wrap-anywhere">{inspectionError}</p>}
          </>
        )}
      >
        <QuickQuestions disabled={disabled} ask={diagnosis.ask} />
        {(verdict || state?.obsolete_draft_id) && state?.ticket_allowed && !stateError && !review && !receipt && (
          <Button size="lg" className="w-full" disabled={disabled} onClick={diagnosis.requestDraft}>
            <IconDoc className="shrink-0" /> {state.obsolete_draft_id ? rebuildTicketMessage : ticketMessage}
          </Button>
        )}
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
          <Panel tone="paper"><TicketStamp ticketId={receipt.ticket_id} /></Panel>
        )}
      </ChatThread>
      {page && <PdfPageModal api={api} target={page} close={() => setPage(undefined)} />}
    </>
  )
}
