import { Link, useSearchParams } from 'react-router'
import { useAudit } from '../../../application/fleet'
import type { MechanicApi } from '../../../application/ports'
import { useVehicles } from '../../../application/vehicles'
import { formatCitation } from '../../../domain/chat'
import type { AuditRecord } from '../../../domain/fleet'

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
      <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-sm text-slate-300">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-medium text-slate-100">{record.login}</span>
          {record.vehicle_id && (
            <Link
              to={`/fleet/${encodeURIComponent(record.vehicle_id)}`}
              className="inline-flex min-h-11 items-center text-sky-200 underline-offset-4 hover:underline lg:min-h-0"
            >
              {record.vehicle_id}
            </Link>
          )}
          {record.session_id && <span>{record.session_id}</span>}
        </div>
        <time dateTime={record.ts}>{dateTime.format(new Date(record.ts))}</time>
      </header>
      <h2 className="font-semibold whitespace-pre-wrap">{record.question ?? 'Вопрос отсутствует'}</h2>
      <dl className="grid min-w-0 gap-x-3 gap-y-3 border-t border-slate-700 pt-3 text-sm sm:grid-cols-2 2xl:grid-cols-3">
        <div className="min-w-0">
          <dt className="text-slate-300">Инструменты</dt>
          <dd>{record.tools.map((tool) => Object.hasOwn(toolNames, tool) ? toolNames[tool] : 'Неизвестный инструмент').join(', ') || '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-slate-300">Источники</dt>
          <dd>{record.citations.map(formatCitation).join(' · ') || '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-slate-300">Заявка</dt>
          <dd>{record.ticket_id ?? '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-slate-300">Токены</dt>
          <dd>Вход {record.tokens_in?.toLocaleString('ru-RU') ?? '—'} · выход {record.tokens_out?.toLocaleString('ru-RU') ?? '—'}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-slate-300">Стоимость, долл. США</dt>
          <dd>{record.cost === null ? '—' : record.cost.replace('.', ',')}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-slate-300">Задержка</dt>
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
    <main className="grid min-w-0 gap-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="page-title">Журнал агента</h1>
        <label className="grid w-full min-w-0 gap-1 text-sm font-medium sm:w-64">
          Машина
          <select
            className="field"
            value={vehicle}
            onChange={(event) => setFilters(event.target.value ? { vehicle: event.target.value } : {})}
          >
            <option value="">Все машины</option>
            {vehicles.map((id) => <option key={id} value={id}>{id}</option>)}
          </select>
        </label>
      </div>
      {audit.isPending && <p role="status" className="panel">Загружаем журнал…</p>}
      {audit.isError && !audit.isFetchNextPageError && (
        <div className="panel">
          <p role="alert">Не удалось загрузить журнал агента.</p>
          <button className="secondary-button mt-3" onClick={() => void audit.refetch()}>Повторить</button>
        </div>
      )}
      {audit.isSuccess && turns.length === 0 && <p className="panel text-slate-300">Ходов агента по этому фильтру пока нет.</p>}
      {turns.length > 0 && (
        <ul aria-label="Ходы агента" className="grid min-w-0 gap-4 lg:grid-cols-2">
          {turns.map((record, index) => <AuditTurn key={`${record.ts}:${record.login}:${index}`} record={record} />)}
        </ul>
      )}
      {audit.isFetchNextPageError && <p role="alert" className="text-red-200">Не удалось загрузить следующие записи.</p>}
      {audit.hasNextPage && (
        <button type="button" className="secondary-button justify-self-center" disabled={audit.isFetching}
          onClick={() => void audit.fetchNextPage({ cancelRefetch: false })}
        >
          {audit.isFetchingNextPage ? 'Загружаем…' : audit.isFetchNextPageError ? 'Повторить загрузку' : 'Показать ещё'}
        </button>
      )}
    </main>
  )
}
