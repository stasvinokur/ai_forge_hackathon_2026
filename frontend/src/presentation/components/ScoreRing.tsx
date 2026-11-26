import { statusTone } from './statusTone'
import type { StatusTone } from './statusTone'

interface ScoreRingProps {
  score: number | null
  threshold: number
  greyZone: readonly [lo: number, hi: number]
  tone: StatusTone
}

export function ScoreRing({ score, threshold, greyZone: [lo, hi], tone }: ScoreRingProps) {
  const scoreLabel = score?.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const thresholdLabel = threshold.toLocaleString('ru-RU')
  const label = scoreLabel === undefined
    ? `Уровень отклонения недоступен, порог ${thresholdLabel}`
    : `Уровень отклонения ${scoreLabel} при пороге ${thresholdLabel}`

  return (
    <div className="relative size-32 shrink-0">
      <svg width="128" height="128" viewBox="0 0 128 128" role="img" aria-label={label} fill="none">
        <g strokeWidth="10" transform="rotate(-90 64 64)">
          <circle cx="64" cy="64" r="54" stroke="var(--color-line)" />
          {hi > lo && (
            <circle cx="64" cy="64" r="54" pathLength="1" stroke="#5b6675" strokeDasharray={`${hi - lo} 1`} strokeDashoffset={-lo} />
          )}
          {score !== null && score > 0 && (
            <circle
              cx="64" cy="64" r="54" pathLength="1" stroke={statusTone[tone].color} strokeLinecap="round"
              strokeDasharray={`${score} 1`} className="animate-score-draw"
            />
          )}
        </g>
        <line x1="64" y1="15" x2="64" y2="3" transform={`rotate(${threshold * 360} 64 64)`} stroke="var(--color-text)" strokeWidth="2" />
      </svg>
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
        <span className="font-display text-[30px] leading-tight font-bold text-text">{scoreLabel ?? '—'}</span>
        <span className="text-[11px] font-semibold text-text-2">порог {thresholdLabel}</span>
      </div>
    </div>
  )
}
