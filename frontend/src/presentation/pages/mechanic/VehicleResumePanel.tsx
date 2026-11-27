import type { ResumeExchange, ResumeTicket, VehicleResume } from '../../../domain/vehicle'
import { Panel } from '../../components/Panel'
import { SectionLabel } from '../../components/SectionLabel'
import { StatusPill } from '../../components/StatusPill'
import type { StatusTone } from '../../components/statusTone'

const dateTime = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })

const answerStatus: Record<ResumeExchange['status'], [StatusTone, string]> = {
  answered: ['ok', 'Ответ дан'],
  partial: ['warn', 'Частичный ответ'],
  conflict: ['warn', 'Расхождение в источниках'],
  not_found: ['neutral', 'Сведения не найдены'],
  refused: ['neutral', 'Ответ недоступен'],
  error: ['danger', 'Ход завершился без ответа'],
}

const ticketStatus: Record<ResumeTicket['state'], [StatusTone, string]> = {
  draft: ['info', 'Черновик'],
  approved: ['info', 'Подтверждён'],
  sending: ['warn', 'Отправляется'],
  created: ['ok', 'Создана'],
  failed: ['danger', 'Не отправлен'],
  unknown: ['warn', 'Требует сверки с ТОиР'],
}

function CheckLabel({ session, code }: { session: string | null; code: string | null }) {
  return session ? <>Проверка {session}{code && ` · ${code}`}</> : <>Без выбранной проверки</>
}

function TicketList({ title, entries }: { title: string; entries: ResumeTicket[] }) {
  if (!entries.length) return null
  return (
    <div className="grid min-w-0 gap-2">
      <SectionLabel as="h3">{title}</SectionLabel>
      <ul className="grid min-w-0 gap-2">
        {entries.map((entry) => {
          const [tone, label] = ticketStatus[entry.state]
          return (
            <li key={entry.draft_id} className="grid min-w-0 gap-1 rounded-xl border border-line bg-inset p-3 text-sm">
              <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                <span className="min-w-0 font-mono font-bold text-info-text">{entry.ticket_id ?? entry.draft_id}</span>
                <StatusPill tone={tone}>{label}</StatusPill>
              </div>
              <p className="text-xs text-muted"><CheckLabel session={entry.session_id} code={entry.anomaly_type} /></p>
              <p className="text-xs text-muted">
                <time dateTime={entry.created_at}>{dateTime.format(new Date(entry.created_at))}</time>
                {entry.created_by && <> · {entry.created_by}</>}
              </p>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

export function VehicleResumePanel({ resume }: { resume?: VehicleResume }) {
  if (!resume) return null
  const pending = resume.pending_reconciliation ?? []
  if (!(resume.exchanges.length || resume.open_drafts.length || resume.tickets.length || pending.length)) return null
  return (
    <Panel as="section" aria-labelledby="vehicle-resume-title" className="grid gap-3 wrap-anywhere">
      <SectionLabel as="h2" id="vehicle-resume-title">На чём остановились</SectionLabel>
      <TicketList title="Незавершённая сверка с ТОиР" entries={pending} />
      {resume.exchanges.length > 0 && (
        <ol className="grid min-w-0 gap-2">
          {resume.exchanges.map((exchange) => {
            const [tone, label] = answerStatus[exchange.status]
            return (
              <li key={exchange.id} className="grid min-w-0 gap-1.5 rounded-xl border border-line bg-inset p-3 text-sm">
                <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                  <p className="min-w-0 text-xs text-muted">
                    <time dateTime={exchange.created_at}>{dateTime.format(new Date(exchange.created_at))}</time>
                    {exchange.login && <> · {exchange.login}</>}
                  </p>
                  <StatusPill tone={tone}>{label}</StatusPill>
                </div>
                <p className="text-xs text-muted">
                  <CheckLabel session={exchange.session_id} code={exchange.anomaly_type} />
                  {exchange.anomaly_title && <> · {exchange.anomaly_title}</>}
                </p>
                {exchange.question && <p className="font-bold">{exchange.question}</p>}
                {exchange.summary && <p className="text-text-2">{exchange.summary}</p>}
                {exchange.inspection_confirmed && <p className="text-xs text-ok-text">Дефект подтверждён осмотром</p>}
                {exchange.draft_id && (
                  <p className="text-xs text-muted">
                    Черновик {exchange.draft_id}{exchange.ticket_id && <> · Заявка ТОиР {exchange.ticket_id}</>}
                  </p>
                )}
              </li>
            )
          })}
        </ol>
      )}
      <TicketList title="Открытые черновики" entries={resume.open_drafts} />
      <TicketList title="Заявки ТОиР" entries={resume.tickets} />
    </Panel>
  )
}
