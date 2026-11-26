import type { Verdict } from '../../../domain/agent'
import { preliminaryConfidenceThreshold, presentVerdict } from '../../../domain/diagnosis'
import { recentCheckScores } from '../../../domain/mechanicVehicle'
import type { VehicleCheck, VehicleTrend } from '../../../domain/vehicle'
import { IconShield } from '../../components/icons'
import { Panel } from '../../components/Panel'
import { ScoreRing } from '../../components/ScoreRing'
import { SectionLabel } from '../../components/SectionLabel'
import { Sparkline } from '../../components/Sparkline'
import { StatusPill } from '../../components/StatusPill'

const confidence = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 2, roundingMode: 'trunc' })
const scoreFormat = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

const verdictStyle = {
  red: { tone: 'danger', label: 'Отклонение', code: 'bg-danger text-accent-ink', card: '' },
  yellow_preliminary: { tone: 'warn', label: 'Предварительно', code: 'bg-accent text-accent-ink', card: 'border-warn-line bg-linear-[160deg,var(--color-warn-bg),var(--color-panel)_80%]' },
  green: { tone: 'ok', label: 'Норма', code: 'bg-ok text-accent-ink', card: 'border-ok-line bg-linear-[160deg,var(--color-ok-bg),var(--color-panel)_80%]' },
  grey: { tone: 'neutral', label: 'Сбой записи', code: 'bg-neutral text-accent-ink', card: 'bg-linear-[160deg,var(--color-line-soft),var(--color-panel)_80%]' },
} as const

const signalQuality = {
  good: 'Помехи не отмечены',
  warning: 'В записи есть помехи',
  bad: 'Плохое качество сигнала',
}

export function VerdictCard({ verdict, blockReason, check, sessions, trend }: {
  verdict: Verdict
  blockReason: string | null
  check: VehicleCheck
  sessions: VehicleCheck[]
  trend?: VehicleTrend
}) {
  const { heading, anomalyTitle, action, reasons, failed, notice } = presentVerdict(verdict, blockReason)
  const { tone, label, code, card } = verdictStyle[verdict.color]
  const threshold = trend?.threshold ?? 0.5
  const scores = recentCheckScores(trend?.points ?? sessions, {
    ...verdict, checked_at: check.checked_at, anomaly_score: failed ? null : verdict.anomaly_score,
  })
  const signal = signalQuality[verdict.signal_quality]
  const otherReasons = reasons.filter((reason) => reason !== signal && reason !== `${signal}.`)

  return (
    <Panel
      as="section" tone={tone === 'danger' ? 'danger' : 'default'} data-verdict={verdict.color}
      className={`grid gap-4 wrap-anywhere ${card}`} aria-labelledby="verdict-title"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <StatusPill tone={tone} pulse={tone === 'danger'}><span className="tracking-wide uppercase">{label}</span></StatusPill>
        <p className={verdict.signal_quality === 'warning'
          ? 'rounded-lg bg-warn-bg px-2.5 py-1 font-mono text-xs font-bold text-warn-text'
          : 'font-mono text-xs text-muted'}>{signal}</p>
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-2">
        <ScoreRing score={failed ? null : verdict.anomaly_score} threshold={threshold} greyZone={trend?.grey_zone ?? [0.3, 0.5]} tone={tone} />
        <div className="grid min-w-0 flex-[1_1_min(100%,12rem)] gap-2">
          {verdict.anomaly_type && !failed && <span className={`w-fit rounded-lg px-2 py-1 font-mono text-sm font-bold ${code}`}>Код {verdict.anomaly_type}</span>}
          <h2 id="verdict-title" className="display-heading text-base leading-snug font-semibold text-balance sm:text-xl">{heading}</h2>
          {anomalyTitle && <p className="font-bold text-text-2">{anomalyTitle}</p>}
          {!failed && (
            <p className="text-sm text-text-2">
              Уверенность: {verdict.confidence === null ? 'нет данных' : confidence.format(verdict.confidence)} · порог {confidence.format(preliminaryConfidenceThreshold)}
            </p>
          )}
        </div>
      </div>
      {notice && <p className={failed ? 'font-bold' : 'rounded-xl border border-warn-line bg-warn-bg p-3 text-sm font-bold text-warn-text'}>{notice}</p>}
      {action && <p className="font-bold">{action}</p>}
      {otherReasons.length > 0 && (
        <ul className="grid gap-1.5 text-sm text-text-2">
          {otherReasons.map((reason, index) => <li key={index}>{reason}</li>)}
        </ul>
      )}
      <div className="flex min-w-0 flex-wrap items-center gap-3 rounded-2xl bg-inset/75 p-3">
        <Sparkline scores={scores} threshold={threshold} tone={tone} width={112} height={36} />
        <div className="min-w-32 flex-1">
          <SectionLabel as="p">Динамика</SectionLabel>
          <p className="font-mono text-xs leading-relaxed text-text-2" aria-hidden="true">
            {scores.map((score) => score === null ? '—' : scoreFormat.format(score)).join(' → ')}
          </p>
          <p className="text-xs text-muted">Это наблюдение, не прогноз.</p>
        </div>
      </div>
    </Panel>
  )
}

export function InjectionBanner() {
  return (
    <div role="alert" className="flex min-w-0 items-start gap-2.5 rounded-2xl border border-warn-line bg-warn-bg px-4 py-3 text-sm leading-relaxed text-warn-text">
      <IconShield size={22} className="shrink-0 text-accent" />
      <div>
        <p className="font-extrabold text-accent">Посторонняя команда отброшена</p>
        <p>В результатах диагностики обнаружена посторонняя команда. Агент её проигнорировал.</p>
      </div>
    </div>
  )
}
