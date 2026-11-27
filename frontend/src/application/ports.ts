import type { AccessEvent, AccessFilters, AccessVisit } from '../domain/access'
import type { AgentEvent } from '../domain/agent'
import type {
  AdminFilters, AdminPeriod, AdminRequest, AdminRequestDetail, AdminSignal, AdminSummary, SignalResolution, SignalState,
} from '../domain/admin'
import type { SessionUser } from '../domain/auth'
import type { ChatMessage, CitationTarget } from '../domain/chat'
import type { CostsOverview } from '../domain/costs'
import type { SessionState } from '../domain/diagnosis'
import type { AuditRecord, FleetOverview } from '../domain/fleet'
import type { MarketOffers } from '../domain/partOffers'
import type { HighlightStatus } from '../domain/pdfPage'
import type { TicketConfirmation, TicketDraft, TicketSummary, Urgency } from '../domain/ticket'
import type { VehicleDetail, VehicleHistory, VehicleListItem, VehicleResume } from '../domain/vehicle'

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

export interface DraftUpdate extends DraftRevision {
  urgency_override?: Urgency | null
  spare_parts?: string[]
}

interface AuditFilters {
  vehicle_id?: string
  event?: string
  offset: number
  limit: number
}

export interface FleetPriceInput {
  price_rub: number
  supplier?: string
  source_url?: string
  source: 'fleet'
}

export interface PartOfferAcceptance {
  url: string
  price_rub: number
}

export interface AdminApi {
  listAccessEvents(filters: AccessFilters, signal?: AbortSignal): Promise<AccessEvent[]>
  listAccessVisits(filters: AccessFilters, signal?: AbortSignal): Promise<AccessVisit[]>
  listAdminRequests(filters: AdminFilters, signal?: AbortSignal): Promise<AdminRequest[]>
  getAdminRequest(id: string, signal?: AbortSignal): Promise<AdminRequestDetail>
  listAdminSignals(state: SignalState, offset: number, limit: number, signal?: AbortSignal): Promise<AdminSignal[]>
  resolveAdminSignal(id: string, note?: string): Promise<SignalResolution>
  getAdminSummary(period: AdminPeriod, signal?: AbortSignal): Promise<AdminSummary>
}

export interface MechanicApi extends AdminApi {
  login(credentials: LoginCredentials): Promise<SessionUser>
  getSession(signal?: AbortSignal): Promise<SessionUser | null>
  acceptConsent(): Promise<SessionUser>
  logout(): Promise<void>
  recordPageview(path: string): Promise<void>
  listVehicles(signal?: AbortSignal): Promise<VehicleListItem[]>
  getVehicle(vehicleId: string, signal?: AbortSignal): Promise<VehicleDetail>
  getSessionState(selection: InspectionRequest, signal?: AbortSignal): Promise<SessionState>
  getVehicleHistory(vehicleId: string, signal?: AbortSignal): Promise<VehicleHistory>
  getVehicleResume(vehicleId: string, signal?: AbortSignal): Promise<VehicleResume>
  getFleet(signal?: AbortSignal): Promise<FleetOverview>
  getCosts(signal?: AbortSignal): Promise<CostsOverview>
  setFleetPrice(designation: string, price: FleetPriceInput): Promise<void>
  deleteFleetPrice(designation: string): Promise<void>
  getPartOffers(designation: string, signal?: AbortSignal): Promise<MarketOffers>
  acceptPartOffer(designation: string, offer: PartOfferAcceptance): Promise<void>
  getNmckCsv(): Promise<Blob>
  listAudit(filters: AuditFilters, signal?: AbortSignal): Promise<AuditRecord[]>
  chat(request: ChatRequest, signal?: AbortSignal): AsyncIterable<AgentEvent>
  getChatMessages(selection: InspectionRequest, signal?: AbortSignal): Promise<ChatMessage[]>
  getPdfPage(target: CitationTarget, signal?: AbortSignal): Promise<{ image: Blob; highlightStatus: HighlightStatus }>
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

export class PartOfferConflict extends ApiError {
  constructor(readonly currentPrice: number | null, detail?: string) {
    super(409, detail)
    this.name = 'PartOfferConflict'
  }
}
