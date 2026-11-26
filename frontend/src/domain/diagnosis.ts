import type { Verdict } from './agent'
import type { TicketDraft } from './ticket'

const inspectionRequired = 'Подтвердите осмотр'
const engineMismatch = 'Код не соответствует конструкции двигателя'

export interface SessionState {
  verdict: Verdict | null
  injection_detected: boolean
  inspection_confirmed: boolean
  ticket_allowed: boolean
  ticket_block_reason: string | null
  draft: TicketDraft | null
}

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

export function presentVerdict(verdict: Verdict, blockReason?: string | null) {
  const presentation = verdictStyles[verdict.color]
  const reasons = verdict.reasons
  if (verdict.color === 'yellow_preliminary') {
    const mismatch = blockReason?.startsWith(engineMismatch) || reasons.some((reason) =>
      /не соответствует конструкции двигателя|^код требует проверки\.?$|код [^.]*неприменим/iu.test(reason.trim()),
    )
    const missing = reasons.some((reason) => reason.startsWith('В справочнике нет сведений об этом коде'))
    if (mismatch || missing) {
      return {
        ...presentation,
        heading: mismatch ? 'Требует проверки: код не подходит к двигателю' : 'Требует проверки: нет данных о коде для двигателя',
        action: 'Проверьте карточку машины и осмотрите узел по симптомам',
        reasons: reasons.filter((reason) => reason !== 'Код требует проверки.' &&
          reason !== 'Проверьте карточку машины и комплектацию. Осмотрите узел по симптомам.'),
      }
    }
  }
  const anomaly = verdict.anomaly_title || verdict.anomaly_type
  return {
    ...presentation,
    heading: verdict.color === 'red' && anomaly ? `Отклонение: ${anomaly}` : presentation.heading,
    reasons: reasons.filter((reason) => reason !== presentation.action),
  }
}

export function canConfirmInspection(state: Omit<SessionState, 'draft'> | undefined): boolean {
  return !!state?.verdict && !state.inspection_confirmed && state.ticket_block_reason === inspectionRequired
}
