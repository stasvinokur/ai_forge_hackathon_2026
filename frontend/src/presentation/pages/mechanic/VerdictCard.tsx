import type { Verdict } from '../../../domain/agent'
import { hasEngineMismatch, presentVerdict } from '../../../domain/diagnosis'

const confidence = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 0 })

export function VerdictCard({ verdict }: { verdict: Verdict }) {
  const { heading, classes, action } = presentVerdict(verdict)
  const preliminary = verdict.color === 'yellow_preliminary'
  const red = verdict.color === 'red'
  const reasons = verdict.reasons.filter((reason) => reason !== action)
  const signalNote = verdict.signal_quality === 'good' ? 'Помехи не отмечены' : 'В записи есть помехи'
  const showSignal = preliminary && !reasons.some((reason) => reason.startsWith(signalNote))

  return (
    <section className={`verdict-card min-w-0 wrap-anywhere ${classes}`} aria-labelledby="verdict-title">
      <h2 id="verdict-title" className="flex items-baseline gap-2 text-2xl leading-tight font-bold">
        <span className="size-3 shrink-0 rounded-full bg-current" aria-hidden="true" />
        <span>{heading}</span>
      </h2>
      {action && <p className="mt-2 font-medium text-slate-50">{action}</p>}
      {(preliminary || red) && (
        <div className="mt-3 flex flex-wrap gap-2 text-sm text-slate-100">
          {red && verdict.anomaly_type && <span className="verdict-badge">Код {verdict.anomaly_type}</span>}
          <span className="verdict-badge">
            Уверенность: {verdict.confidence === null ? 'нет данных' : confidence.format(verdict.confidence)}
          </span>
          {showSignal && <span className="verdict-badge">{signalNote}</span>}
        </div>
      )}
      {hasEngineMismatch(verdict) && <p className="verdict-badge mt-3 w-fit font-semibold">Код не соответствует конструкции двигателя</p>}
      {reasons.length > 0 && (
        <ul className="mt-3 grid gap-1.5 text-sm text-slate-200">
          {reasons.map((reason, index) => <li key={index}>{reason}</li>)}
        </ul>
      )}
    </section>
  )
}

export function InjectionBanner() {
  return (
    <p role="alert" className="min-w-0 rounded-xl border border-amber-600 bg-amber-950/55 px-4 py-3 text-sm leading-relaxed text-amber-100">
      В ответе ML обнаружен посторонний текст-команда, он проигнорирован.
    </p>
  )
}
