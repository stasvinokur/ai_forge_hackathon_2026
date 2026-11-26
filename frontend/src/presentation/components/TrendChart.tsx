import { useId } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { VehicleTrend } from '../../domain/vehicle'

const shortDate = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short' })
const fullDate = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })
const formatScore = (value: number) => value.toLocaleString('ru-RU', { maximumFractionDigits: 4 })

export function TrendChart({ trend }: { trend: VehicleTrend }) {
  const titleId = useId()
  const [lower, upper] = trend.grey_zone
  const points = trend.points
    .toSorted((left, right) => Date.parse(left.checked_at) - Date.parse(right.checked_at))
    .map((point) => ({
      ...point,
      score: point.status === 'check_failed' ? null : point.anomaly_score,
    }))
  const dates = new Map(points.map(({ session_id, checked_at }) => [session_id, new Date(checked_at)]))
  const gaps = points.filter(({ status }) => status === 'check_failed')

  return (
    <figure className="grid min-w-0 gap-3 rounded-[22px] border border-line bg-panel p-4 wrap-anywhere sm:p-6" aria-labelledby={titleId}>
      <h2 id={titleId} className="display-heading text-base font-semibold">Динамика показателя отклонения</h2>
      {points.length > 0 ? (
        <>
          <div className="flex flex-wrap gap-x-4 gap-y-2 text-sm text-text-2">
            <span className="inline-flex items-center gap-2">
              <span aria-hidden="true" className="w-4 border-t-2 border-info" /> Показатель
            </span>
            <span className="inline-flex items-center gap-2">
              <span aria-hidden="true" className="w-4 border-t-2 border-dashed border-accent" /> Порог {formatScore(trend.threshold)}
            </span>
            <span className="inline-flex items-center gap-2">
              <span aria-hidden="true" className="size-3 rounded-sm bg-neutral" /> Серая зона {formatScore(lower)}–{formatScore(upper)}
            </span>
          </div>
          <ResponsiveContainer width="100%" height={232} initialDimension={{ width: 260, height: 232 }}>
            <LineChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--color-line)" />
              <XAxis
                dataKey="session_id"
                tickFormatter={(id: string) => shortDate.format(dates.get(id))}
                tick={{ fill: 'var(--color-text-2)', fontSize: 11 }}
                minTickGap={12}
                padding={{ left: 7, right: 7 }}
              />
              <YAxis
                domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} width={34}
                tick={{ fill: 'var(--color-text-2)', fontSize: 11 }}
                tickFormatter={formatScore}
              />
              <ReferenceArea y1={lower} y2={upper} fill="var(--color-neutral)" fillOpacity={0.27} stroke="none" className="trend-grey-zone" />
              <ReferenceLine y={trend.threshold} stroke="var(--color-accent)" strokeDasharray="5 4" className="trend-threshold" />
              {gaps.map(({ session_id }) => (
                <ReferenceLine key={session_id} x={session_id} stroke="var(--color-neutral)" strokeDasharray="2 4" className="trend-gap" />
              ))}
              <Tooltip
                labelFormatter={(id) => dates.has(String(id)) ? fullDate.format(dates.get(String(id))) : ''}
                formatter={(score) => typeof score === 'number' ? formatScore(score) : '—'}
                contentStyle={{ color: "var(--color-text)", background: 'var(--color-panel-2)', borderColor: 'var(--color-line)', borderRadius: 8 }}
              />
              <Line
                dataKey="score" name="Показатель" type="linear" stroke="var(--color-info)" strokeWidth={2.5}
                dot={{ r: 3, fill: 'var(--color-info)' }} connectNulls={false} isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </>
      ) : <p className="text-sm text-muted">Данных для графика пока нет.</p>}
      <figcaption className="grid gap-2 text-sm text-muted">
        {gaps.length > 0 && (
          <p>
            Сбой записи · {gaps.map(({ session_id, checked_at }) => `${session_id} (${fullDate.format(new Date(checked_at))})`).join(', ')}
          </p>
        )}
        {trend.observation && <p>{trend.observation}</p>}
      </figcaption>
    </figure>
  )
}
