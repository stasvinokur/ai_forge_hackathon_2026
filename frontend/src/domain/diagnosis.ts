import type { Verdict } from './agent'
import type { TicketDraft } from './ticket'

const inspectionRequired = 'Подтвердите осмотр'
const engineMismatch = 'Код не соответствует конструкции двигателя'

// config/triage.yaml: preliminary_confidence
export const preliminaryConfidenceThreshold = 0.6

export interface SessionState {
  obsolete_draft_id?: string | null
  verdict: Verdict | null
  injection_detected: boolean
  inspection_confirmed: boolean
  ticket_allowed: boolean
  ticket_block_reason: string | null
  draft: TicketDraft | null
}

const verdictMessages = {
  green: { heading: 'Норма — можно эксплуатировать', action: '' },
  yellow_preliminary: {
    heading: 'Предварительно: модель не уверена',
    action: 'Проверьте результат осмотром.',
  },
  red: {
    heading: 'Отклонение',
    action: 'Риск при эксплуатации. Осмотрите узел перед выездом.',
  },
  grey: { heading: 'Сбой записи — повторите запись', action: '' },
} satisfies Record<Verdict['color'], { heading: string; action: string }>

export function presentVerdict(verdict: Verdict, blockReason?: string | null) {
  const presentation = verdictMessages[verdict.color]
  const reasons = verdict.reasons
  const failed = verdict.status === 'check_failed' || verdict.signal_quality === 'bad'
  const belowThreshold = verdict.confidence !== null && verdict.confidence < preliminaryConfidenceThreshold
  const preliminary = verdict.color === 'yellow_preliminary'
  const needsInspection = preliminary && blockReason === inspectionRequired
  let notice: string | null = null
  if (verdict.signal_quality === 'bad') {
    notice = 'Запись непригодна: выводов о двигателе нет, повторите запись'
  } else if (!failed && verdict.rerecord_recommended) {
    notice = 'Сначала повторите запись. Осмотр узла по-прежнему доступен.'
  } else if (!failed && belowThreshold) {
    notice = needsInspection
      ? 'Ниже порога — вердикт предварительный: сначала осмотр, потом заявка'
      : 'Уверенность ниже порога.'
  } else if (!failed && preliminary && verdict.signal_quality === 'warning') {
    notice = needsInspection
      ? 'Из-за помех вердикт предварительный: сначала осмотр, потом заявка'
      : 'Помехи снижают надёжность проверки.'
  }
  if (preliminary) {
    const mismatch = blockReason?.startsWith(engineMismatch) || reasons.some((reason) =>
      /не соответствует конструкции двигателя|^код требует проверки\.?$|код [^.]*неприменим/iu.test(reason.trim()),
    )
    const missing = reasons.some((reason) => reason.startsWith('В справочнике нет сведений об этом коде'))
    if (mismatch || missing) {
      return {
        ...presentation,
        failed,
        notice,
        heading: mismatch ? 'Требует проверки: код не подходит к двигателю' : 'Требует проверки: нет данных о коде для двигателя',
        anomalyTitle: null,
        action: 'Проверьте карточку машины и осмотрите узел по симптомам',
        reasons: reasons.filter((reason) => reason !== 'Код требует проверки.' &&
          reason !== 'Проверьте карточку машины и комплектацию. Осмотрите узел по симптомам.'),
      }
    }
  }
  const anomaly = verdict.anomaly_title || verdict.anomaly_type
  return {
    ...presentation,
    failed,
    notice,
    action: notice ? '' : presentation.action,
    heading: verdict.color === 'red' && anomaly ? `Отклонение: ${anomaly}` : presentation.heading,
    anomalyTitle: preliminary ? verdict.anomaly_title : null,
    reasons: reasons.filter((reason) => reason !== presentation.action &&
      !(verdict.signal_quality === 'bad' && reason === 'Запись непригодна для проверки. Повторите запись.')),
  }
}

export function canConfirmInspection(state: Omit<SessionState, 'draft'> | undefined): boolean {
  return !!state?.verdict && !state.inspection_confirmed && state.ticket_block_reason === inspectionRequired
}
