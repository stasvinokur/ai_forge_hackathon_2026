import { sparklineGeometry } from '../../domain/sparkline'
import { statusTone } from './statusTone'
import type { StatusTone } from './statusTone'

interface SparklineProps {
  scores: readonly (number | null)[]
  threshold: number
  tone: StatusTone
  width?: number
  height?: number
}

export function Sparkline({ scores, threshold, tone, width = 96, height = 34 }: SparklineProps) {
  const { segments, thresholdY } = sparklineGeometry(scores, threshold, width, height)
  const color = statusTone[tone].color
  const readings = scores.map((score) => score === null ? 'нет показателя' : score.toLocaleString('ru-RU'))
  const label = `Динамика уровня отклонения: ${readings.join(' → ') || 'нет проверок'}. Порог ${threshold.toLocaleString('ru-RU')}`
  const lastPoint = scores.at(-1) != null ? segments.at(-1)?.at(-1) : undefined

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} className="max-w-full shrink-0">
      <line x1="0" y1={thresholdY} x2={width} y2={thresholdY} stroke="#5b6675" strokeDasharray="3 3" />
      {segments.map((segment) => {
        const start = segment[0]
        if (segment.length === 1) {
          return start === lastPoint ? null : <circle key={start.x} cx={start.x} cy={start.y} r="2.5" fill={color} />
        }
        const points = segment.map(({ x, y }) => `${x},${y}`).join(' ')
        return <polyline key={start.x} points={points} fill="none" stroke={color} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
      })}
      {lastPoint && <circle cx={lastPoint.x} cy={lastPoint.y} r="3.5" fill={color} />}
    </svg>
  )
}
