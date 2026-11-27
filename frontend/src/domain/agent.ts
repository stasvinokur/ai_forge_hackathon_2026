import type { AnswerStatus } from './answerStatus'
import type { TicketDraft } from './ticket'
import type { CheckStatus, SignalQuality } from './vehicle'

export interface Verdict {
  vehicle_id: string
  session_id: string
  status: CheckStatus
  anomaly_type: string | null
  anomaly_title: string | null
  anomaly_score: number | null
  confidence: number | null
  signal_quality: SignalQuality
  color: 'green' | 'yellow_preliminary' | 'red' | 'grey'
  reasons: string[]
  references: { doc_id: string; page: number }[]
  inspection_confirmed: boolean
  rerecord_recommended?: boolean
}

export interface CitationPage {
  designation: string
  pdf_page: number
  doc_id: string
}

export interface Citation extends CitationPage {
  chunk_id: string
  excerpt?: string
}

interface AnswerStep {
  text: string
  citations: (Citation & { excerpt: string })[]
}

export interface NormConflictRow {
  value: string
  unit: string
  designation: string
  pdf_page: number
  condition: string
}

export interface PartsOffer {
  title: string
  url: string
  domain: string
  snippet: string
}

export interface PartsOffers {
  designation: string
  offers: PartsOffer[]
}

export interface AgentAnswer {
  kind: 'direct' | 'diagnostic'
  sections: Partial<Record<'answer' | 'observations' | 'hypotheses' | 'limitations', string>> &
    Partial<Record<'checks' | 'repair', string | { steps: AnswerStep[] }>>
  citations: Citation[]
  refusal_reason: string | null
  status?: AnswerStatus | null
  source?: 'vehicle_memory' | null
  nearest?: (CitationPage & { excerpt: string })[]
  norms_conflict?: NormConflictRow[] | null
  manufacturer_contact?: { organization: string; quote: string; citation: Citation } | null
  parts_offers?: PartsOffers[] | null
  parts_search_notice?: string | null
}

interface AgentEventData {
  tool_started: { tool: string }
  // Промежуточный текст, если поток его передаёт. Итог приходит в answer.
  delta: { text: string }
  verdict: Verdict
  injection_warning: { message: string }
  parts_offers: PartsOffers
  ticket_draft: TicketDraft
  answer: AgentAnswer
  error: { message: string }
  done: {
    rounds: number
    usage: { prompt: number; completion: number; cached_tokens: number; cost: string | null }
  }
}

export type AgentEvent = {
  [Name in keyof AgentEventData]: { event: Name; data: AgentEventData[Name] }
}[keyof AgentEventData]
