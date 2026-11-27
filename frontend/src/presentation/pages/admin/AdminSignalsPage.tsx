import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { useAdminSignals, useResolveAdminSignal } from '../../../application/admin'
import type { AdminApi } from '../../../application/ports'
import type { AdminSignal, SignalState } from '../../../domain/admin'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import {
  AdminFeedback, AdminField, AdminPager, formatAdminTime, inputClass, linkClass, RequestMeta, RequestStatusPill,
} from './adminComponents'

function SignalCard({ item, api }: { item: AdminSignal; api: AdminApi }) {
  const [editing, setEditing] = useState(false)
  const resolve = useResolveAdminSignal(api)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const note = String(new FormData(event.currentTarget).get('note') ?? '').trim()
    resolve.mutate({ id: item.id, note: note || undefined })
  }

  return (
    <Panel as="article" className="grid gap-3">
      <RequestStatusPill status={item.type} />
      <RequestMeta item={item} />
      <h3 className="wrap-anywhere font-bold">{item.question}</h3>
      <p className="text-sm text-text-2">{item.reason}</p>
      {item.resolution && (
        <div className="min-w-0 rounded-xl border border-line-soft bg-inset p-3 text-sm wrap-anywhere">
          <p>Разобрано · {item.resolution.login} · {formatAdminTime(item.resolution.resolved_at)}</p>
          {item.resolution.note && <p className="mt-1 whitespace-pre-wrap text-muted">{item.resolution.note}</p>}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Link className={linkClass} to={`/admin/requests/${item.request_id}`}>Открыть запрос № {item.request_id}</Link>
        {item.state === 'open' && !editing && (
          <Button variant="outline" onClick={() => setEditing(true)}>Разобрано</Button>
        )}
      </div>
      {editing && (
        <form className="grid gap-3" onSubmit={submit}>
          <AdminField label="Заметка (необязательно)">
            <textarea className={`${inputClass} p-3`} name="note" maxLength={2000} rows={3} autoFocus />
          </AdminField>
          {resolve.isError && <p role="alert" className="text-danger-text">Не удалось отметить сигнал. Попробуйте ещё раз.</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={resolve.isPending}>{resolve.isPending ? 'Сохраняем…' : 'Сохранить отметку'}</Button>
            <Button variant="ghost" disabled={resolve.isPending} onClick={() => setEditing(false)}>Отмена</Button>
          </div>
        </form>
      )}
    </Panel>
  )
}

export function AdminSignalsPage({ api }: { api: AdminApi }) {
  const [state, setState] = useState<SignalState>('open')
  const [offset, setOffset] = useState(0)
  const query = useAdminSignals(api, state, offset)

  function select(next: SignalState) {
    setState(next)
    setOffset(0)
  }

  return (
    <main className="grid min-w-0 gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="display-heading text-lg font-bold">Сигналы</h2>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Состояние сигналов">
          <Button variant={state === 'open' ? 'primary' : 'outline'} aria-pressed={state === 'open'} onClick={() => select('open')}>Открытые</Button>
          <Button variant={state === 'resolved' ? 'primary' : 'outline'} aria-pressed={state === 'resolved'} onClick={() => select('resolved')}>Разобранные</Button>
        </div>
      </div>
      <AdminFeedback pending={query.isPending} failed={query.isError} retry={() => void query.refetch()} />
      {query.data && (
        <>
          {query.data.length === 0 && <Panel>{state === 'open' ? 'Открытых сигналов нет.' : 'Разобранных сигналов нет.'}</Panel>}
          <div className="grid gap-3 lg:grid-cols-2">
            {query.data.map((item) => <SignalCard key={item.id} item={item} api={api} />)}
          </div>
          <AdminPager offset={offset} count={query.data.length} change={setOffset} />
        </>
      )}
    </main>
  )
}
