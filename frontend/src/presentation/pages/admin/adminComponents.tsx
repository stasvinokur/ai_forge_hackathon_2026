import type { ReactNode } from 'react'
import { adminPageSize } from '../../../application/admin'
import type { RequestContext, RequestStatus, SignalType } from '../../../domain/admin'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { SectionLabel } from '../../components/SectionLabel'
import { StatusPill } from '../../components/StatusPill'
import type { StatusTone } from '../../components/statusTone'

export const requestStatuses = {
  answered: { label: 'Ответ получен', tone: 'ok' },
  partial: { label: 'Частичный ответ', tone: 'warn' },
  conflict: { label: 'Расхождение в руководствах', tone: 'warn' },
  not_found: { label: 'В руководстве нет ответа', tone: 'warn' },
  refused: { label: 'Отказ', tone: 'neutral' },
  error: { label: 'Ошибка', tone: 'danger' },
} satisfies Record<RequestStatus, { label: string; tone: StatusTone }>

export const signalStatuses = {
  ...requestStatuses,
  inapplicable: { label: 'Код неприменим к двигателю', tone: 'warn' },
} satisfies Record<SignalType | RequestStatus, { label: string; tone: StatusTone }>

export const inputClass = 'min-h-11 w-full min-w-0 rounded-xl border border-line bg-inset px-3 text-sm text-text'
export const linkClass = 'font-bold text-accent underline decoration-accent/45 underline-offset-4 hover:text-accent-hover'
const dateTime = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })

export function formatAdminTime(ts: string) {
  return dateTime.format(new Date(ts))
}

export function formatDuration(ms: number | null) {
  return ms === null ? '—' : `${Math.round(ms).toLocaleString('ru-RU')} мс`
}

export function RequestStatusPill({ status }: { status: RequestStatus | SignalType }) {
  const { label, tone } = signalStatuses[status]
  return <StatusPill tone={tone}>{label}</StatusPill>
}

export function RequestMeta({ item }: { item: RequestContext }) {
  return (
    <div className="flex min-w-0 flex-wrap gap-x-3 gap-y-1 text-sm text-muted">
      <time dateTime={item.ts}>{formatAdminTime(item.ts)}</time>
      <span className="min-w-0 wrap-anywhere">{item.login}</span>
      <span className="min-w-0 wrap-anywhere">ТС {item.vehicle_id}{item.garage_no ? ` · гар. № ${item.garage_no}` : ''}</span>
      {item.engine_model && <span className="min-w-0 wrap-anywhere">{item.engine_model}</span>}
    </div>
  )
}

export function AdminFeedback({ pending, failed, retry }: { pending: boolean; failed: boolean; retry: () => void }) {
  if (pending) return <Panel role="status">Загружаем данные…</Panel>
  if (!failed) return null
  return (
    <Panel role="alert" className="grid justify-items-start gap-3">
      <p>Не удалось загрузить данные.</p>
      <Button variant="outline" onClick={retry}>Повторить</Button>
    </Panel>
  )
}

export function AdminPager({ offset, count, change }: { offset: number; count: number; change: (offset: number) => void }) {
  if (offset === 0 && count < adminPageSize) return null
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <Button variant="outline" disabled={offset === 0} onClick={() => change(Math.max(0, offset - adminPageSize))}>Назад</Button>
      <span className="text-sm text-muted">Страница {Math.floor(offset / adminPageSize) + 1}</span>
      <Button variant="outline" disabled={count < adminPageSize} onClick={() => change(offset + adminPageSize)}>Дальше</Button>
    </div>
  )
}

export function AdminField({ label, children }: { label: string; children: ReactNode }) {
  return <label className="grid min-w-0 gap-1.5"><SectionLabel>{label}</SectionLabel>{children}</label>
}
