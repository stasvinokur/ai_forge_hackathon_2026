import { Link, useLocation, useParams } from 'react-router'
import { useAdminRequest } from '../../../application/admin'
import type { AdminApi } from '../../../application/ports'
import type { AdminRequestDetail, TraceAttempt, TraceEvent } from '../../../domain/admin'
import { Panel } from '../../components/Panel'
import { SectionLabel } from '../../components/SectionLabel'
import { AdminFeedback, formatDuration, linkClass } from './adminComponents'
import { RequestCard } from './AdminRequestsPage'

const eventLabels: Record<string, string> = {
  tool_started: 'Запуск инструмента',
  verdict: 'Вердикт диагностики',
  injection_warning: 'Предупреждение об инструкциях во внешних данных',
  parts_offers: 'Предложения запчастей',
  answer: 'Ответ помощника',
  ticket_draft: 'Черновик заявки',
  error: 'Ошибка',
  interrupted: 'Ход прерван',
  done: 'Ход завершён',
  verifier_retry: 'Замечания проверяющего и повторный вызов',
  verifier: 'Результат проверки ответа',
  verifier_result: 'Изменения после проверки',
  tool_result: 'Результат инструмента',
}

const sectionLabels: Record<string, string> = {
  answer: 'Ответ', observations: 'Наблюдения', hypotheses: 'Гипотезы',
  checks: 'Проверки', repair: 'Ремонт', limitations: 'Ограничения',
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function TraceText({ text }: { text: string }) {
  return <pre className="max-w-full min-w-0 rounded-lg bg-inset p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere">{text}</pre>
}

function Details({ name, text }: { name: string; text: string }) {
  return (
    <details className="min-w-0 rounded-lg border border-line-soft p-3">
      <summary className="cursor-pointer wrap-anywhere text-sm font-bold">{name}</summary>
      <div className="mt-2"><TraceText text={text} /></div>
    </details>
  )
}

function RoundPayload({ entry }: { entry: TraceAttempt }) {
  return (
    <div className="grid min-w-0 gap-2">
      <p className="text-sm text-muted">
        {formatDuration(entry.latency_ms)}
        {entry.usage && ` · токены ${entry.usage.prompt} / ${entry.usage.completion} · из кеша ${entry.usage.cached_tokens}`}
      </p>
      {entry.error && <p className="wrap-anywhere text-danger-text">{entry.error}</p>}
      {entry.content && <Details name="Текст модели" text={entry.content} />}
      {entry.reasoning && <Details name="Рассуждение модели" text={entry.reasoning} />}
      {entry.tool_calls.map((call, index) => (
        <div key={`${call.id}-${index}`} className="grid min-w-0 gap-2 rounded-xl border border-line-soft p-3">
          <p className="wrap-anywhere font-mono text-sm font-bold">{call.name}</p>
          <Details name="Аргументы" text={call.arguments} />
          {call.result != null && <Details name="Результат" text={call.result} />}
          {call.error && <p className="wrap-anywhere text-sm text-danger-text">{call.error}</p>}
        </div>
      ))}
    </div>
  )
}

function Events({ events }: { events: TraceEvent[] }) {
  if (!events.length) return null
  return (
    <div className="grid min-w-0 gap-2">
      {events.map((event, index) => (
        <Details key={index} name={`${formatDuration(event.at_ms)} · ${eventLabels[event.name] ?? event.name}`} text={event.data} />
      ))}
    </div>
  )
}

function StoredAnswer({ detail }: { detail: AdminRequestDetail }) {
  const sections = detail.answer?.sections
  return (
    <Panel as="section" className="grid gap-3">
      <SectionLabel as="h3">Ответ и источники</SectionLabel>
      {isRecord(sections) && Object.entries(sections).map(([key, value]) => (
        <div key={key} className="grid gap-1">
          {key !== 'answer' && <p className="text-sm font-bold">{sectionLabels[key] ?? key}</p>}
          {typeof value === 'string' && <p className="whitespace-pre-wrap wrap-anywhere">{value}</p>}
          {isRecord(value) && Array.isArray(value.steps) && (
            <ol className="grid list-decimal gap-1 ps-5">
              {value.steps.filter(isRecord).map((step, index) => <li key={index} className="wrap-anywhere">{String(step.text ?? '')}</li>)}
            </ol>
          )}
        </div>
      ))}
      {detail.answer
        ? <Details name="Сохранённый ответ целиком" text={JSON.stringify(detail.answer, null, 2)} />
        : <p className="text-muted">Ответ отсутствует.</p>}
      {detail.sources.length > 0 && (
        <ul className="grid gap-2 text-sm text-text-2">
          {detail.sources.filter(isRecord).map((source, index) => (
            <li key={index} className="rounded-lg bg-inset p-3 wrap-anywhere">
              {String(source.designation ?? source.doc_id ?? '')} · стр. {String(source.pdf_page ?? '—')}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

export function AdminRequestPage({ api }: { api: AdminApi }) {
  const { id = '' } = useParams()
  const { state } = useLocation()
  const query = useAdminRequest(api, id)
  const detail = query.data

  return (
    <main className="grid min-w-0 gap-4">
      <Link className={`${linkClass} w-fit`} to={{ pathname: '/admin/requests', search: typeof state === 'string' ? state : '' }}>К журналу запросов</Link>
      <h2 className="display-heading text-lg font-bold">Запрос № {id}</h2>
      <AdminFeedback pending={query.isPending} failed={query.isError} retry={() => void query.refetch()} />
      {detail && (
        <>
          <RequestCard item={detail} detail />
          {(detail.error || detail.error_detail) && (
            <Panel tone="danger" className="grid gap-2 wrap-anywhere">
              <SectionLabel as="h3">Ошибки хода</SectionLabel>
              {detail.error && <p>{detail.error}</p>}
              {detail.error_detail && <p>{detail.error_detail}</p>}
            </Panel>
          )}
          <StoredAnswer detail={detail} />
          <section className="grid min-w-0 gap-3" aria-labelledby="trace-title">
            <h3 id="trace-title" className="display-heading font-bold">Хронология хода</h3>
            {!detail.rounds.length && !detail.events.length && <Panel>Для этого запроса хронология отсутствует.</Panel>}
            {detail.events.some((event) => event.round === null) && (
              <Panel as="article" className="grid gap-3">
                <SectionLabel as="h3">События до вызова модели</SectionLabel>
                <Events events={detail.events.filter((event) => event.round === null)} />
              </Panel>
            )}
            {detail.rounds.map((round) => (
              <Panel as="article" key={round.number} className="grid gap-3">
                <SectionLabel as="h3">Раунд {round.number}</SectionLabel>
                <RoundPayload entry={round} />
                {round.error_detail && round.error_detail !== round.error && <p className="wrap-anywhere text-sm text-danger-text">{round.error_detail}</p>}
                {(round.attempts.length > 1 || (round.error && round.attempts.length > 0)) && (
                  <details className="grid rounded-lg border border-line-soft p-3">
                    <summary className="cursor-pointer text-sm font-bold">Попытки модели ({round.attempts.length})</summary>
                    {round.attempts.map((attempt) => (
                      <div key={attempt.number} className="mt-3 grid min-w-0 gap-2 border-t border-line-soft pt-2">
                        <SectionLabel as="p">Попытка {attempt.number}</SectionLabel>
                        <RoundPayload entry={attempt} />
                      </div>
                    ))}
                  </details>
                )}
                <Events events={detail.events.filter((event) => event.round === round.number)} />
              </Panel>
            ))}
          </section>
        </>
      )}
    </main>
  )
}
