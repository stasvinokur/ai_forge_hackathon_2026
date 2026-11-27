import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { adminPageSize, useAccessEvents, useAccessVisits } from '../../../application/admin'
import type { AdminApi } from '../../../application/ports'
import type { AccessFilters, AccessKind } from '../../../domain/access'
import type { Role } from '../../../domain/auth'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { AdminFeedback, AdminField, AdminPager, formatDuration, inputClass } from './adminComponents'

const eventLabels: Record<AccessKind, string> = {
  api: 'Запрос API', page: 'Просмотр экрана', login: 'Вход', login_failed: 'Неудачный вход', logout: 'Выход',
}
const visitKinds: readonly AccessKind[] = ['login', 'login_failed', 'logout', 'page']
const roles: Record<Role, string> = { admin: 'Администратор', chief: 'Главный механик', mechanic: 'Механик' }
const dateFormat = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit' })
const timeFormat = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' })

function VisitTime({ ts }: { ts: string }) {
  const date = new Date(ts)
  return <time className="whitespace-nowrap" dateTime={ts}>{dateFormat.format(date)} {timeFormat.format(date)}</time>
}

function localDay(value: FormDataEntryValue | null, nextDay = false) {
  if (!value) return undefined
  const date = new Date(`${value}T00:00:00`)
  if (nextDay) date.setDate(date.getDate() + 1)
  return date.toISOString()
}

function AccessTable({ label, columns, children }: { label: string; columns: string[]; children: ReactNode }) {
  return (
    <Panel className="overflow-x-auto" role="region" aria-label={label} tabIndex={0}>
      <table aria-label={label} className="w-full text-left text-sm whitespace-nowrap [&_td]:px-3 [&_td]:py-2.5 [&_th]:px-3 [&_th]:pb-2">
        <thead className="text-muted"><tr>{columns.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
        <tbody className="divide-y divide-line-soft border-t border-line-soft align-top">{children}</tbody>
      </table>
    </Panel>
  )
}

export function AdminAccessPage({ api }: { api: AdminApi }) {
  const [visitOffset, setVisitOffset] = useState(0)
  const [filters, setFilters] = useState<AccessFilters>({ kind: visitKinds, limit: adminPageSize, offset: 0 })
  const visits = useAccessVisits(api, visitOffset)
  const events = useAccessEvents(api, filters)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const kind = data.get('kind')
    setFilters({
      login: String(data.get('login') ?? '').trim() || undefined,
      kind: kind === 'visits' ? visitKinds : kind ? [kind as AccessKind] : undefined,
      from: localDay(data.get('from')),
      to: localDay(data.get('to'), true),
      limit: adminPageSize,
      offset: 0,
    })
  }

  return (
    <main className="grid min-w-0 gap-6">
      <section className="grid min-w-0 gap-3" aria-labelledby="visits-heading">
        <h2 id="visits-heading" className="display-heading text-lg font-bold">Сводка визитов</h2>
        <AdminFeedback pending={visits.isPending} failed={visits.isError} retry={() => void visits.refetch()} />
        {visits.data?.length === 0 && <Panel>Визитов пока нет.</Panel>}
        {!!visits.data?.length && (
          <AccessTable label="Визиты" columns={['Логин', 'Роль', 'IP-адрес', 'Устройство', 'Первый заход', 'Последний заход', 'Действий', 'Экраны']}>
            {visits.data.map((visit) => (
              <tr key={visit.id}>
                <td>{visit.login ?? 'Аноним'}</td>
                <td>{visit.role ? roles[visit.role] : '—'}</td>
                <td>{visit.ip ?? '—'}</td>
                <td>{[visit.browser, visit.os].filter(Boolean).join(' · ') || '—'}</td>
                <td><VisitTime ts={visit.first_at} /></td>
                <td><VisitTime ts={visit.last_at} /></td>
                <td>{visit.event_count}</td>
                <td>
                  {visit.pages.length ? (
                    <ol className="grid list-decimal gap-1 pl-4">
                      {visit.pages.map((path, index) => <li key={`${index}:${path}`}>{path}</li>)}
                    </ol>
                  ) : '—'}
                </td>
              </tr>
            ))}
          </AccessTable>
        )}
        {visits.data && <AdminPager offset={visitOffset} count={visits.data.length} change={setVisitOffset} />}
      </section>

      <section className="grid min-w-0 gap-3" aria-labelledby="access-events-heading">
        <h2 id="access-events-heading" className="display-heading text-lg font-bold">Лента событий</h2>
        <Panel>
          <form className="grid min-w-0 items-end gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,1fr)_16rem_repeat(2,minmax(0,1fr))_auto]" onSubmit={submit}>
            <AdminField label="Логин"><input className={inputClass} name="login" /></AdminField>
            <AdminField label="Тип события">
              <select className={inputClass} name="kind" defaultValue="visits">
                <option value="visits">Посещения (входы и экраны)</option>
                <option value="">Все события</option>
                {Object.entries(eventLabels).map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}
              </select>
            </AdminField>
            <AdminField label="С даты"><input className={inputClass} name="from" type="date" /></AdminField>
            <AdminField label="По дату"><input className={inputClass} name="to" type="date" /></AdminField>
            <Button type="submit">Применить</Button>
          </form>
        </Panel>
        <AdminFeedback pending={events.isPending} failed={events.isError} retry={() => void events.refetch()} />
        {events.data?.length === 0 && <Panel>Событий нет.</Panel>}
        {!!events.data?.length && (
          <AccessTable label="События" columns={['Время', 'Событие', 'Логин', 'Роль', 'IP-адрес', 'Метод и путь', 'Статус', 'Длительность']}>
            {events.data.map((item) => (
              <tr key={item.id}>
                <td><VisitTime ts={item.ts} /></td>
                <td>{eventLabels[item.kind]}</td>
                <td>{item.login ?? 'Аноним'}</td>
                <td>{item.role ? roles[item.role] : '—'}</td>
                <td>{item.ip ?? '—'}</td>
                <td>{item.kind === 'page' ? item.path : `${item.method} ${item.path}`}</td>
                <td>{item.status}</td>
                <td>{formatDuration(item.duration_ms)}</td>
              </tr>
            ))}
          </AccessTable>
        )}
        {events.data && <AdminPager offset={filters.offset} count={events.data.length} change={(offset) => setFilters({ ...filters, offset })} />}
      </section>
    </main>
  )
}
