import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { adminPageSize, useAdminRequests } from '../../../application/admin'
import type { AdminApi } from '../../../application/ports'
import type { AdminRequest, RequestStatus } from '../../../domain/admin'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { StatusPill } from '../../components/StatusPill'
import {
  AdminFeedback, AdminField, AdminPager, formatDuration, inputClass, linkClass, RequestMeta, RequestStatusPill, requestStatuses,
} from './adminComponents'

function parseStatus(value: string | null): RequestStatus | undefined {
  return value && Object.hasOwn(requestStatuses, value) ? value as RequestStatus : undefined
}

export function RequestCard({ item, detail = false, journalSearch }: { item: AdminRequest; detail?: boolean; journalSearch?: string }) {
  return (
    <Panel as="article" className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <RequestStatusPill status={item.status} />
        {item.interrupted ? <StatusPill tone="danger">Прервано</StatusPill> : item.has_error && item.status !== 'error' && <StatusPill tone="danger">Была ошибка</StatusPill>}
      </div>
      <RequestMeta item={item} />
      {detail ? <p className="whitespace-pre-wrap wrap-anywhere font-bold">{item.question}</p> : (
        <Link className={`${linkClass} block max-w-fit wrap-anywhere`} to={`/admin/requests/${item.id}`} state={journalSearch}>{item.question || `Запрос № ${item.id}`}</Link>
      )}
      <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
        <li>{formatDuration(item.latency_ms)}</li>
        <li>Токены входа / выхода {item.tokens_in ?? '—'} / {item.tokens_out ?? '—'}</li>
        {item.cached_tokens !== null && <li>Из кеша {item.cached_tokens}</li>}
        <li>Стоимость {item.cost === null ? '—' : `$${item.cost}`}</li>
        <li>Раунды {item.round_count ?? '—'}</li>
        <li>Инструменты {item.tool_count}</li>
        {item.answer_kind && <li>{item.answer_kind === 'diagnostic' ? 'Диагностический ответ' : 'Прямой ответ'}</li>}
        {item.session_id && <li className="min-w-0 wrap-anywhere">Сессия {item.session_id}</li>}
        {item.draft_id && <li className="min-w-0 wrap-anywhere">Черновик {item.draft_id}</li>}
        {item.ticket_id && <li className="min-w-0 wrap-anywhere">Заявка {item.ticket_id}</li>}
      </ul>
    </Panel>
  )
}

export function AdminRequestsPage({ api }: { api: AdminApi }) {
  const [params, setParams] = useSearchParams()
  const rawOffset = Number(params.get('offset'))
  const offset = Number.isSafeInteger(rawOffset) && rawOffset >= 0 ? rawOffset : 0
  const status = parseStatus(params.get('status'))
  const filters = {
    vehicle_id: params.get('vehicle_id') || undefined,
    login: params.get('login') || undefined,
    date_from: params.get('date_from') || undefined,
    date_to: params.get('date_to') || undefined,
    status,
    offset,
    limit: adminPageSize,
  }
  const query = useAdminRequests(api, filters)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const next = new URLSearchParams()
    for (const [key, value] of new FormData(event.currentTarget)) {
      if (typeof value === 'string' && value.trim()) next.set(key, value.trim())
    }
    setParams(next)
  }

  function page(nextOffset: number) {
    const next = new URLSearchParams(params)
    next.set('offset', String(nextOffset))
    setParams(next)
  }

  return (
    <main className="grid min-w-0 gap-4">
      <h2 className="display-heading text-lg font-bold">Журнал запросов</h2>
      <Panel>
        <form key={JSON.stringify({ ...filters, offset: 0 })} className="grid gap-3" onSubmit={submit}>
          <div className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <AdminField label="Машина"><input className={inputClass} name="vehicle_id" defaultValue={filters.vehicle_id} /></AdminField>
            <AdminField label="Механик"><input className={inputClass} name="login" defaultValue={filters.login} /></AdminField>
            <AdminField label="Статус">
              <select className={inputClass} name="status" defaultValue={status ?? ''}>
                <option value="">Все статусы</option>
                {Object.entries(requestStatuses).map(([value, view]) => <option key={value} value={value}>{view.label}</option>)}
              </select>
            </AdminField>
            <AdminField label="Дата с"><input className={inputClass} name="date_from" type="date" defaultValue={filters.date_from} /></AdminField>
            <AdminField label="Дата по"><input className={inputClass} name="date_to" type="date" defaultValue={filters.date_to} /></AdminField>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="submit">Применить фильтры</Button>
            <Button variant="ghost" onClick={(event) => { event.currentTarget.form?.reset(); setParams({}) }}>Сбросить</Button>
          </div>
        </form>
      </Panel>
      <AdminFeedback pending={query.isPending} failed={query.isError} retry={() => void query.refetch()} />
      {query.data && (
        <>
          {query.data.length === 0 && <Panel>Запросы не найдены.</Panel>}
          {query.data.map((item) => <RequestCard key={item.id} item={item} journalSearch={params.toString()} />)}
          <AdminPager offset={offset} count={query.data.length} change={page} />
        </>
      )}
    </main>
  )
}
