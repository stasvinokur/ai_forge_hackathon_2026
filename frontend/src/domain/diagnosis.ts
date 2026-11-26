import type { Verdict } from './agent'

const verdictStyles = {
  green: { heading: 'Норма — можно эксплуатировать', classes: 'verdict-green', action: '' },
  yellow_preliminary: {
    heading: 'Предварительно: модель не уверена',
    classes: 'verdict-yellow',
    action: 'Проверьте результат осмотром.',
  },
  red: {
    heading: 'Отклонение',
    classes: 'verdict-red',
    action: 'Риск при эксплуатации. Осмотрите узел перед выездом.',
  },
  grey: { heading: 'Сбой записи — повторите запись', classes: 'verdict-grey', action: '' },
} satisfies Record<Verdict['color'], { heading: string; classes: string; action: string }>

export function presentVerdict(verdict: Verdict) {
  const presentation = verdictStyles[verdict.color]
  const anomaly = verdict.anomaly_title || verdict.anomaly_type
  return verdict.color === 'red' && anomaly
    ? { ...presentation, heading: `Отклонение: ${anomaly}` }
    : presentation
}

export function canConfirmInspection(verdict: Verdict): boolean {
  return verdict.status === 'anomaly' && verdict.color === 'yellow_preliminary' && !verdict.inspection_confirmed
}

export function canRequestTicket(verdict: Verdict): boolean {
  return verdict.status === 'anomaly' &&
    (verdict.color === 'red' || (verdict.color === 'yellow_preliminary' && verdict.inspection_confirmed))
}

export function hasEngineMismatch(verdict: Verdict): boolean {
  return verdict.reasons.some((reason) =>
    /не соответствует конструкции двигателя|^код требует проверки\.?$|код [^.]*неприменим/iu.test(reason.trim()),
  )
}
