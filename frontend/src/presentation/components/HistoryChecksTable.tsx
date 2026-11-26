import { useId } from 'react'
import { checkStatusLabel } from '../../domain/vehicle'
import type { SignalQuality, VehicleCheck } from '../../domain/vehicle'
import { Panel } from './Panel'
import { StatusPill } from './StatusPill'

const dateTime = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })
const decimal = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 4 })
const percent = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 1 })
const qualityLabel: Record<SignalQuality, string> = { good: 'Хорошее', warning: 'С помехами', bad: 'Плохое' }
const columns = ['Дата', 'Проверка', 'Статус', 'Отклонение', 'Показатель', 'Уверенность', 'Качество записи']
const statusTone = { normal: 'ok', anomaly: 'danger', check_failed: 'neutral' } as const

export function HistoryChecksTable({ checks }: { checks: VehicleCheck[] }) {
  const titleId = useId()

  return (
    <Panel as="section" className="@container grid gap-3" aria-labelledby={titleId}>
      <h2 id={titleId} className="display-heading text-base font-semibold">История проверок</h2>
      {checks.length ? (
        <table role="table" aria-labelledby={titleId} className="block w-full text-left text-sm @min-[41rem]:table">
          <thead role="rowgroup" className="sr-only @min-[41rem]:not-sr-only">
            <tr role="row" className="border-b border-line text-muted">
              {columns.map((column) => <th role="columnheader" key={column} scope="col" className="px-1.5 py-2 font-medium">{column}</th>)}
            </tr>
          </thead>
          <tbody role="rowgroup" className="grid gap-2 @min-[41rem]:table-row-group">
            {checks.map((check) => {
              const values = [
                <time dateTime={check.checked_at}>{dateTime.format(new Date(check.checked_at))}</time>,
                check.session_id,
                <StatusPill tone={statusTone[check.status]}>{checkStatusLabel[check.status]}</StatusPill>,
                [check.anomaly_type, check.anomaly_title].filter(Boolean).join(' · ') || '—',
                check.status === 'check_failed' || check.anomaly_score === null ? '—' : decimal.format(check.anomaly_score),
                check.confidence === null ? '—' : percent.format(check.confidence),
                qualityLabel[check.signal_quality],
              ]
              return (
                <tr
                  role="row"
                  key={check.session_id}
                  className="grid gap-2 rounded-2xl border border-line bg-inset p-3 @min-[41rem]:table-row @min-[41rem]:border-0 @min-[41rem]:border-b @min-[41rem]:bg-transparent @min-[41rem]:last:border-b-0"
                >
                  {values.map((value, index) => (
                    <td role="cell" key={columns[index]} className="grid min-w-0 grid-cols-[minmax(0,7.5rem)_minmax(0,1fr)] items-center gap-2 align-top @min-[41rem]:table-cell @min-[41rem]:px-1.5 @min-[41rem]:py-2">
                      <span aria-hidden="true" className="text-muted wrap-anywhere @min-[41rem]:hidden">{columns[index]}</span>
                      <span className={`min-w-0 wrap-anywhere ${[1, 4, 5].includes(index) ? 'font-mono text-text-2' : ''}`}>{value}</span>
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      ) : <p className="text-sm text-muted">У машины пока нет проверок.</p>}
    </Panel>
  )
}
