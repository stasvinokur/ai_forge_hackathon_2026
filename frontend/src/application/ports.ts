import type { AgentEvent } from '../domain/agent'
import type { SessionUser } from '../domain/auth'
import type { ChatMessage, CitationTarget } from '../domain/chat'
import type { TicketConfirmation, TicketDraft, TicketSummary, Urgency } from '../domain/ticket'
import type { VehicleDetail, VehicleSummary } from '../domain/vehicle'

export interface LoginCredentials {
  login: string
  password: string
}

export interface InspectionRequest {
  vehicle_id: string
  session_id: string
}

export interface ChatRequest extends InspectionRequest {
  message: string
  draft_requested?: boolean
}

interface DraftRevision {
  revision: number
}

interface DraftUpdate extends DraftRevision {
  urgency_override: Urgency | null
}

export interface MechanicApi {
  login(credentials: LoginCredentials): Promise<SessionUser>
  getSession(signal?: AbortSignal): Promise<SessionUser | null>
  acceptConsent(): Promise<SessionUser>
  logout(): Promise<void>
  listVehicles(signal?: AbortSignal): Promise<VehicleSummary[]>
  getVehicle(vehicleId: string, signal?: AbortSignal): Promise<VehicleDetail>
  chat(request: ChatRequest, signal?: AbortSignal): AsyncIterable<AgentEvent>
  getChatMessages(selection: InspectionRequest, signal?: AbortSignal): Promise<ChatMessage[]>
  getPdfPage(target: CitationTarget, signal?: AbortSignal): Promise<Blob>
  confirmInspection(request: InspectionRequest, signal?: AbortSignal): Promise<{ inspection_confirmed: true }>
  listTickets(vehicleId: string, signal?: AbortSignal): Promise<TicketSummary[]>
  updateTicketDraft(draftId: string, request: DraftUpdate): Promise<TicketDraft>
  confirmTicketDraft(draftId: string, request: DraftRevision): Promise<TicketConfirmation>
}

export class ApiError extends Error {
  constructor(readonly status: number, message = `Сервер вернул ошибку (${status}).`) {
    super(message)
    this.name = 'ApiError'
  }
}
