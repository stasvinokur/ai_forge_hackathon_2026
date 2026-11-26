export type Urgency = 'low' | 'medium' | 'high'

export type TicketState = 'draft' | 'approved' | 'sending' | 'created' | 'failed' | 'unknown'

export interface TicketPart {
  designation: string
  name: string | null
  qty: number
  doc_id: string
  pdf_page: number
  from_kit: boolean
  selected: boolean
  condition: string | null
}

export interface TicketDraft {
  draft_id: string
  revision: number
  state: TicketState
  recommended_urgency: Urgency
  urgency: Urgency
  urgency_reason: string | null
  references_ui: { manual: string; pdf_page: number; doc_id: string }[]
  parts_ui: TicketPart[]
  ticket_id?: string | null
  message?: string | null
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

export const urgencyMeaning: Record<Urgency, string> = {
  high: 'Дефектовка до выпуска в рейс',
  medium: 'Дефектовка на ближайшем ТО, машина работает под наблюдением',
  low: 'Узел проверяется на следующей проверке',
}

export const unknownTicketMessage = 'Результат отправки неизвестен, проверьте в ТОиР'
export const ticketReconciliationLabel = 'Требует сверки с ТОиР'

export function canSendTicket(state: TicketState): boolean {
  return state === 'draft' || state === 'approved'
}

export function canEditTicketParts(state: TicketState): boolean {
  return state === 'draft'
}

export function toggleTicketPart(parts: readonly TicketPart[], designation: string): TicketPart[] {
  return parts.map((part) => part.designation === designation ? { ...part, selected: !part.selected } : part)
}

export function selectedPartDesignations(parts: readonly TicketPart[]): string[] {
  return parts.filter((part) => part.selected).map((part) => part.designation)
}
