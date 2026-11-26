import type { AuditRecord, FleetOverview, FleetVehicle } from '../domain/fleet'
import type { TicketSummary } from '../domain/ticket'
import type { VehicleCheck, VehicleDetail, VehicleHistory, VehicleSummary } from '../domain/vehicle'

const checks: VehicleCheck[] = [0.39, 0.66, null, 0.75, 0.92].map((score, index) => ({
  session_id: `S-00${index + 1}`,
  checked_at: `2026-11-${16 + index}T10:00:00+03:00`,
  status: score === null ? 'check_failed' : score < 0.5 ? 'normal' : 'anomaly',
  anomaly_type: score !== null && score >= 0.5 ? 'F02' : null,
  anomaly_title: score !== null && score >= 0.5 ? 'Низкое давление масла' : null,
  anomaly_score: score,
  confidence: score === null ? null : 0.91,
  signal_quality: score === null ? 'bad' : 'good',
}))

const priorityVehicleSummary: VehicleSummary = {
  vehicle_id: 'O263CH47', garage_no: 'Г-104', make: 'МАЗ', model: 'МАЗ-5337',
  vehicle_type: 'грузовой автомобиль', engine_model: 'ЯМЗ-236М2', fuel: 'дизель',
  last_session_id: 'S-005', last_checked_at: '2026-11-20T10:00:00+03:00', last_status: 'anomaly',
  triage: 'quarantine',
}

export const priorityVehicle: FleetVehicle = {
  ...priorityVehicleSummary,
  last_anomaly_type: 'F02', last_anomaly_score: 0.92,
  recent_scores: checks.map(({ session_id, checked_at, status, anomaly_score }) => ({ session_id, checked_at, status, anomaly_score })),
  ticket_ids: [], needs_toir_check: false,
  reason: 'F02 0,92 — низкое давление масла, высокий риск.',
  repeat_codes: ['F02'],
}

const ticket: TicketSummary = {
  ticket_id: 'TKT-0042', draft_id: 'draft-42', state: 'created',
  session_id: 'S-005', anomaly_type: 'F02', urgency: 'high',
  created_by: 'demo-mechanic', created_at: '2026-11-26T10:00:00+03:00',
}

const audit: AuditRecord = {
  ts: '2026-11-26T10:00:00+03:00', login: 'demo-mechanic', event: 'agent_turn',
  vehicle_id: priorityVehicle.vehicle_id, session_id: 'S-005', question: 'Почему упало давление масла?',
  tools: ['search_manual'], citations: [{ designation: '236-3902150-Б РЭ', pdf_page: 248, doc_id: 'yamz236_re', chunk_id: 'c-1' }],
  answer_kind: 'diagnostic', ticket_id: ticket.ticket_id,
  tokens_in: 120, tokens_out: 35, cost: '0.00001234', latency_ms: 425,
}

const quarantined = Array.from({ length: 10 }, (_, index): FleetVehicle => ({
  ...priorityVehicle, vehicle_id: `A${index + 100}AA98`, repeat_codes: [],
}))
const attention = Array.from({ length: 14 }, (_, index): FleetVehicle => ({
  ...priorityVehicle, vehicle_id: `B${index + 100}BB98`, engine_model: 'ЯМЗ-536', triage: 'attention',
  reason: 'Проследите за отклонением при следующей проверке.', repeat_codes: [],
}))
const normal = Array.from({ length: 25 }, (_, index): FleetVehicle => ({
  ...priorityVehicle, vehicle_id: `C${index + 100}CC98`, engine_model: 'ЯМЗ-536', triage: 'normal', last_status: 'normal',
  last_anomaly_type: null, last_anomaly_score: 0, recent_scores: [{ ...priorityVehicle.recent_scores[4], status: 'normal', anomaly_score: 0 }],
  reason: 'Проверка не выявила отклонений.', repeat_codes: [],
}))

export function fleetFixture({ role = 'chief', auditHistory = [], needsToirCheck = false }: {
  role?: 'chief' | 'mechanic'
  auditHistory?: Partial<AuditRecord>[]
  needsToirCheck?: boolean
} = {}) {
  let ticketCreated = false

  return {
    createTicket() { ticketCreated = true },
    response(path: string): Response {
      const url = new URL(path, 'http://fake.test')
      const plate = priorityVehicle.vehicle_id
      const tickets = ticketCreated ? [ticket] : []
      const summary: VehicleSummary = { ...priorityVehicleSummary, triage: ticketCreated ? 'in_repair' : 'quarantine' }
      const listItem = { ...priorityVehicle, ...summary, needs_toir_check: needsToirCheck, ticket_ids: tickets.map(({ ticket_id }) => ticket_id) }
      const vehicle: FleetVehicle = ticketCreated
        ? { ...listItem, reason: 'Заявка на ремонт уже создана.', delay_cost: null }
        : { ...listItem, delay_cost: { failed_node: 'двигатель', failure_median: 764_000, n: 2 } }
      switch (url.pathname) {
        case '/api/auth/me':
          return Response.json({ login: `demo-${role}`, role, consent_granted: true })
        case '/api/fleet': {
          const engine = url.searchParams.get('engine_model')
          const ordered = ticketCreated
            ? [...quarantined, ...attention, vehicle, ...normal]
            : [vehicle, ...quarantined, ...attention, ...normal]
          const vehicles = ordered.filter(({ engine_model }) => !engine || engine_model === engine)
          const counts = { normal: 0, attention: 0, quarantine: 0, in_repair: 0 }
          for (const { triage } of vehicles) counts[triage]++
          return Response.json({ vehicles, counts } satisfies FleetOverview)
        }
        case `/api/vehicles/${plate}/history`:
          return Response.json({
            vehicle: summary, checks: checks.toReversed(), tickets,
            trend: { points: checks, threshold: 0.5, grey_zone: [0.3, 0.5], observation: 'Показатель вырос с 0,39 до 0,92.' },
          } satisfies VehicleHistory)
        case `/api/vehicles/${plate}`:
          return Response.json({ ...summary, sessions: checks.toReversed() } satisfies VehicleDetail)
        case '/api/vehicles':
          return Response.json([vehicle, ...quarantined, ...attention, ...normal])
        case `/api/chat/${plate}/messages`:
          return Response.json([])
        case '/api/tickets':
          return Response.json(url.searchParams.get('vehicle_id') === plate ? tickets : [])
        case '/api/audit': {
          const event = url.searchParams.get('event')
          const selectedVehicle = url.searchParams.get('vehicle_id')
          const offset = Number(url.searchParams.get('offset') ?? '0')
          const limit = Number(url.searchParams.get('limit') ?? '100')
          const records = [
            ...auditHistory.map((record) => ({ ...audit, ...record })),
            audit,
            { ...audit, vehicle_id: 'A100AA98', question: 'Как проверить охлаждение?', cost: '0' },
            { ...audit, event: 'login', question: 'Запись о входе' },
          ].filter((record) => (!event || record.event === event) && (!selectedVehicle || record.vehicle_id === selectedVehicle))
          return Response.json(records.slice(offset, offset + limit))
        }
        default: {
          const check = checks.find(({ session_id }) => url.pathname === `/api/vehicles/${plate}/sessions/${session_id}/state`)
          if (check) {
            return Response.json({
              verdict: null, injection_detected: false, inspection_confirmed: false,
              ticket_allowed: false, ticket_block_reason: null, draft: null,
            })
          }
          return Response.json({ detail: 'Маршрут не найден.' }, { status: 404 })
        }
      }
    },
  }
}
