import { Link, useSearchParams } from 'react-router'
import { useAudit } from '../../../application/fleet'
import type { MechanicApi } from '../../../application/ports'
import { useVehicles } from '../../../application/vehicles'
import { formatCitation } from '../../../domain/chat'
import type { AuditRecord } from '../../../domain/fleet'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { StatusPill } from '../../components/StatusPill'
import { fleetLink, fleetTitle } from './fleetStyles'

const dateTime = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'medium' })
const toolNames: Readonly<Record<string, string>> = {
  get_diagnosis: 'Результат проверки',
  search_manual: 'Поиск в руководстве',
  read_page: 'Чтение страницы',
  get_vehicle_history: 'История машины',
  draft_ticket: 'Черновик заявки',
  search_parts: 'Поиск запчастей',
}

function AuditTurn({ record }: { record: AuditRecord }) {
  return (
    <li className="panel grid min-w-0 gap-3 wrap-anywhere">
      <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm text-muted">
        <StatusPill tone="info">Ход агента</StatusPill>
        <time dateTime={record.ts}>{dateTime.format(new Date(record.ts))}</time>
      </header>
      <h2 className="text-base leading-snug font-extrabold whitespace-pre-wrap">{record.question ?? 'Вопрос отсутствует'}</h2>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm text-muted">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-bold text-text-2">{record.login}</span>
          {record.vehicle_id && (
            <Link
              to={`/fleet/${encodeURIComponent(record.vehicle_id)}`}
              className={`inline-flex min-h-11 min-w-11 max-w-full items-center font-mono ${fleetLink}`}
            >
              {record.vehicle_id}
            </Link>
          )}
          {record.session_id && <span className="font-mono">{record.session_id}</span>}
        </div>
      </div>
      <dl className="grid min-w-0 gap-3 rounded-2xl border border-line-soft bg-inset p-3 text-sm sm:grid-cols-2">
        <div className="min-w-0">
          <dt className="text-xs text-muted">Инструменты</dt>
          <dd>{record.tools.map((tool) => Object.hasOwn(toolNames, tool) ? toolNames[tool] : 'Неизвестный инструмент').join(', ') || '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-muted">Источники</dt>
          <dd>{record.citations.map(formatCitation).join(' · ') || '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-muted">Заявка</dt>
          <dd className="font-mono">{record.ticket_id ?? '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-muted">Токены</dt>
          <dd>Вход {record.tokens_in?.toLocaleString('ru-RU') ?? '—'} · выход {record.tokens_out?.toLocaleString('ru-RU') ?? '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-muted">Стоимость, долл. США</dt>
          <dd className="font-mono">{record.cost === null ? '—' : record.cost.replace('.', ',')}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-muted">Задержка</dt>
          <dd>{record.latency_ms === null ? '—' : `${record.latency_ms.toLocaleString('ru-RU')} мс`}</dd>
        </div>
      </dl>
    </li>
  )
}

export function AuditLogPage({ api }: { api: MechanicApi }) {
  const [filters, setFilters] = useSearchParams()
  const vehicle = filters.get('vehicle') ?? ''
  const audit = useAudit(api, vehicle)
  const fleet = useVehicles(api)
  const turns = audit.data?.pages.flat() ?? []
  const fleetIds = fleet.data?.map(({ vehicle_id }) => vehicle_id) ?? []
  const auditIds = turns.flatMap(({ vehicle_id }) => vehicle_id ? [vehicle_id] : [])
  const vehicles = [...new Set([vehicle, ...fleetIds, ...auditIds].filter(Boolean))]
    .sort((left, right) => left.localeCompare(right, 'ru'))

  return (
    <main className="grid min-w-0 gap-5 sm:gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <h1 className={fleetTitle}>Журнал агента</h1>
        <label className="grid w-full min-w-0 gap-1.5 text-sm font-bold text-muted sm:w-64">
          Машина
          <select
            className="field bg-panel text-sm text-text"
            value={vehicle}
            onChange={(event) => setFilters(event.target.value ? { vehicle: event.target.value } : {})}
          >
            <option value="">Все машины</option>
            {vehicles.map((id) => <option key={id} value={id}>{id}</option>)}
          </select>
        </label>
      </header>
      {audit.isPending && <Panel><p role="status">Загружаем журнал…</p></Panel>}
      {audit.isError && !audit.isFetchNextPageError && (
        <Panel>
          <p role="alert">Не удалось загрузить журнал агента.</p>
          <Button variant="outline" className="mt-3" onClick={() => void audit.refetch()}>Повторить</Button>
        </Panel>
      )}
      {audit.isSuccess && turns.length === 0 && <Panel><p className="text-muted">Ходов агента по этому фильтру пока нет.</p></Panel>}
      {turns.length > 0 && (
        <ul aria-label="Ходы агента" className="grid min-w-0 gap-4 lg:grid-cols-2">
          {turns.map((record, index) => <AuditTurn key={`${record.ts}:${record.login}:${index}`} record={record} />)}
        </ul>
      )}
      {audit.isFetchNextPageError && <p role="alert" className="text-danger-text">Не удалось загрузить следующие записи.</p>}
      {audit.hasNextPage && (
        <Button variant="outline" className="justify-self-center" disabled={audit.isFetching}
          onClick={() => void audit.fetchNextPage({ cancelRefetch: false })}
        >
          {audit.isFetchingNextPage ? 'Загружаем…' : audit.isFetchNextPageError ? 'Повторить загрузку' : 'Показать ещё'}
        </Button>
      )}
    </main>
  )
}
