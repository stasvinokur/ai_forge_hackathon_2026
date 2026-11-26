export type Urgency = 'low' | 'medium' | 'high'

export type TicketState = 'draft' | 'approved' | 'sending' | 'created' | 'failed' | 'unknown'

export interface TicketDraft {
  draft_id: string
  revision: number
  state: TicketState
  recommended_urgency: Urgency
  urgency: Urgency
  urgency_reason: string | null
  payload: {
    vehicle_id: string
    session_id: string
    anomaly_type: string
    conclusion: string
    urgency: Urgency
    operations: string[]
    spare_parts: string[]
    references: { manual: string; pdf_page: number }[]
  }
}

export interface TicketConfirmation {
  draft_id: string
  revision: number
  state: Extract<TicketState, 'created' | 'failed' | 'unknown' | 'sending'>
  ticket_id: string | null
  message: string | null
}

export interface TicketReceipt {
  ticket_id: string
  session_id: string
  anomaly_type: string
  urgency: Urgency
}

export interface TicketSummary extends TicketReceipt {
  draft_id: string
  state: 'created'
  created_by: string
  created_at: string
}

export const urgencyLabel: Record<Urgency, string> = {
  low: 'Низкая',
  medium: 'Средняя',
  high: 'Высокая',
}

export const unknownTicketMessage = 'Результат отправки неизвестен, проверьте в ТОиР'

export function canSendTicket(state: TicketState): boolean {
  return state === 'draft' || state === 'approved'
}

// Обозначения из config/manuals.yaml, которые ТОиР принимает в ссылках заявки.
const manualIds = new Map([
  ['236-3902150-Б РЭ', 'yamz236_re'],
  ['236.01.01 РК', 'yamz236_rk'],
  ['536.3902150 РЭ', 'yamz536_re'],
  ['536.01.02 РК', 'yamz536_rk'],
  ['Двигатели ЗМЗ-5234.10 со сцеплением. Руководство по ремонту', 'zmz5234_rk'],
  ['Руководство по эксплуатации, техническому обслуживанию и ремонту двигателей ЗМЗ-40904.10 и ЗМЗ-40905.10', 'zmz409_rk'],
])

export function ticketSourcePages(references: TicketDraft['payload']['references']) {
  return references.map(({ manual, pdf_page }) => ({ designation: manual, doc_id: manualIds.get(manual) ?? manual, pdf_page }))
}
