"""Сценарии диагностики, чата, заявок и обзора парка."""

from collections import Counter
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from time import monotonic
from typing import Literal

from pydantic import BaseModel, JsonValue

from mechanic.application.agent import Agent, AgentEvent
from mechanic.application.agent.events import CheckContext, evidence_citations
from mechanic.application.errors import (
    UNKNOWN_TICKET_MESSAGE,
    ContractError,
    DraftConflict,
    ExternalServiceError,
    NotFound,
)
from mechanic.application.ports import (
    DiagnosticsPort,
    MechanicStore,
    ToirPort,
    VehicleRepo,
)
from mechanic.application.records import (
    AuditEntry,
    StoredDraft,
    StoredMessage,
    StoredTicket,
)
from mechanic.domain.models import (
    AnomalyCode,
    Diagnosis,
    DiagnosisStatus,
    DiagnosticSession,
    Ticket,
    TicketDraft,
    TicketState,
    Urgency,
    User,
    Vehicle,
    Verdict,
    VerdictColor,
)
from mechanic.domain.rules.applicability import ApplicabilityMatrix
from mechanic.domain.rules.injection import sanitize_diagnosis, sanitize_external_text
from mechanic.domain.rules.ticket_policy import (
    TicketPolicyError,
    UrgencyRule,
    recommend_urgency,
    transition_ticket,
    validate_ticket_request,
)
from mechanic.domain.rules.triage import (
    TriageResult,
    TriageStatus,
    TriageThresholds,
    assess_triage,
    assess_verdict,
)

_EDITABLE_STATES = frozenset({TicketState.DRAFT, TicketState.APPROVED})
_REVISABLE_STATES = _EDITABLE_STATES | {TicketState.FAILED}
_FLEET_ORDER = {
    TriageStatus.QUARANTINE: 0,
    TriageStatus.ATTENTION: 1,
    TriageStatus.IN_REPAIR: 2,
    TriageStatus.NORMAL: 3,
}


class DiagnosisResult(BaseModel, frozen=True):
    diagnosis: Diagnosis
    verdict: Verdict
    injection_detected: bool
    inspection_confirmed: bool


class TicketConfirmation(BaseModel, frozen=True):
    draft_id: str
    revision: int
    state: Literal["created", "failed", "unknown", "sending"]
    ticket_id: str | None
    message: str | None

    @classmethod
    def from_draft(cls, draft: StoredDraft) -> TicketConfirmation:
        return cls.model_validate(
            {
                "draft_id": draft.draft_id,
                "revision": draft.revision,
                "state": draft.state,
                "ticket_id": draft.ticket_id,
                "message": UNKNOWN_TICKET_MESSAGE
                if draft.state == TicketState.UNKNOWN
                else draft.message,
            }
        )


class TicketDraftView(TicketDraft, frozen=True):
    revision: int
    recommended_urgency: Urgency
    urgency: Urgency
    urgency_reason: str


class VehicleHistory(BaseModel, frozen=True):
    vehicle: Vehicle
    checks: tuple[DiagnosticSession, ...]
    tickets: tuple[StoredTicket, ...]
    triage: TriageStatus
    grey_zone_score: float
    observation: str


class FleetItem(BaseModel, frozen=True):
    vehicle: Vehicle
    triage: TriageResult
    repeat_codes: tuple[AnomalyCode, ...]


class FleetOverview(BaseModel, frozen=True):
    vehicles: tuple[FleetItem, ...]
    counts: dict[TriageStatus, int]


class MechanicService:
    def __init__(
        self,
        *,
        vehicles: VehicleRepo,
        diagnostics: DiagnosticsPort,
        agent: Agent,
        toir: ToirPort,
        store: MechanicStore,
        applicability: ApplicabilityMatrix,
        thresholds: TriageThresholds,
        urgency_rules: Mapping[str, UrgencyRule],
    ) -> None:
        self._vehicles = vehicles
        self._diagnostics = diagnostics
        self._agent = agent
        self._toir = toir
        self._store = store
        self._applicability = applicability
        self._thresholds = thresholds
        self._urgency_rules = urgency_rules
        self._checks: dict[tuple[str, str], CheckContext] = {}
        self._announced_checks: dict[
            tuple[str, str, str], tuple[CheckContext, bool]
        ] = {}

    async def get_diagnosis(self, vehicle_id: str, session_id: str) -> DiagnosisResult:
        vehicle = self._vehicles.get_vehicle(vehicle_id)
        result = await self._diagnose(vehicle, session_id)
        self._checks[(vehicle_id, session_id)] = CheckContext(
            result.diagnosis, result.verdict, result.injection_detected
        )
        return result

    async def _diagnose(self, vehicle: Vehicle, session_id: str) -> DiagnosisResult:
        vehicle_id = vehicle.vehicle_id
        raw = await self._diagnostics.diagnose(vehicle_id, session_id)
        if (raw.vehicle_id, raw.session_id) != (vehicle_id, session_id):
            raise ContractError("Сервис диагностики вернул результат другой проверки.")
        diagnosis, detected = sanitize_diagnosis(raw)
        if diagnosis.anomaly_title:
            title = sanitize_external_text(diagnosis.anomaly_title)
            diagnosis = diagnosis.model_copy(
                update={"anomaly_title": title.text or None}
            )
            detected = detected or title.detected
        return DiagnosisResult(
            diagnosis=diagnosis,
            verdict=assess_verdict(
                vehicle, diagnosis, self._applicability, self._thresholds
            ),
            injection_detected=detected,
            inspection_confirmed=self._store.has_confirmed_inspection(
                vehicle_id, session_id
            ),
        )

    async def ask_question(
        self,
        *,
        user: User,
        vehicle_id: str,
        session_id: str | None,
        question: str,
        draft_requested: bool = False,
    ) -> AsyncGenerator[AgentEvent]:
        started = monotonic()
        inspection_confirmed = (
            session_id is not None
            and self._store.has_confirmed_inspection(vehicle_id, session_id)
        )
        check_key = (vehicle_id, session_id) if session_id is not None else None
        announcement_key = (user.login, *check_key) if check_key is not None else None
        cached_check = self._checks.get(check_key) if check_key is not None else None
        previous = (
            self._announced_checks.get(announcement_key) if announcement_key else None
        )
        tools: list[JsonValue] = []
        evidence: list[JsonValue] = []
        answer: dict[str, JsonValue] | None = None
        done: AgentEvent | None = None
        usage: dict[str, JsonValue] = {}
        draft_id: JsonValue = None
        error: JsonValue = None
        error_detail: str | None = None
        duplicate_verdict = False
        try:
            async with aclosing(
                self._agent.run_turn(
                    user=user,
                    vehicle_id=vehicle_id,
                    session_id=session_id,
                    question=question,
                    draft_requested=draft_requested,
                    inspection_confirmed=inspection_confirmed,
                    cached_check=cached_check,
                    announce_check=previous != (cached_check, inspection_confirmed),
                )
            ) as events:
                async for event in events:
                    if event.event == "done":
                        done = event
                        error_detail = event.error_detail
                        event_usage = event.data.get("usage")
                        if isinstance(event_usage, dict):
                            usage = event_usage
                        break
                    if event.event == "tool_started":
                        tools.append(event.data["tool"])
                    elif event.event == "verdict" and event.check is not None:
                        if check_key is not None and announcement_key is not None:
                            announcement = (event.check, inspection_confirmed)
                            self._checks[check_key] = event.check
                            duplicate_verdict = (
                                self._announced_checks.get(announcement_key)
                                == announcement
                            )
                            if duplicate_verdict:
                                continue
                            self._announced_checks[announcement_key] = announcement
                    elif event.event == "injection_warning" and duplicate_verdict:
                        continue
                    elif event.event == "ticket_draft":
                        draft = self._store.save_draft(
                            TicketDraft.model_validate(event.data),
                            login=user.login,
                            inspection_confirmed=inspection_confirmed,
                            cited_evidence=event.cited_evidence,
                        )
                        draft_id = draft.draft_id
                        evidence.extend(evidence_citations(draft.cited_evidence))
                        event = AgentEvent(
                            "ticket_draft",
                            self.draft_view(draft).model_dump(mode="json"),
                        )
                    elif event.event == "answer":
                        answer = event.data
                        citations = answer.get("citations")
                        if isinstance(citations, list):
                            evidence.extend(
                                item for item in citations if item not in evidence
                            )
                    elif event.event == "error":
                        error = event.data.get("message")
                    yield event
        finally:
            self._store.record_turn(
                user.login,
                vehicle_id,
                session_id,
                question,
                answer,
                {
                    "tools": tools,
                    "evidence": evidence,
                    "answer_kind": answer.get("kind") if answer is not None else None,
                    "draft_id": draft_id,
                    "ticket_id": None,
                    "tokens_in": usage.get("prompt"),
                    "tokens_out": usage.get("completion"),
                    "cached_tokens": usage.get("cached_tokens"),
                    "cost": usage.get("cost"),
                    "latency_ms": round((monotonic() - started) * 1000, 3),
                    "error": error,
                    "error_detail": error_detail,
                    "interrupted": done is None,
                },
            )
        if done is not None:
            yield done

    def draft_ticket(
        self, *, user: User, vehicle_id: str, session_id: str
    ) -> AsyncGenerator[AgentEvent]:
        return self.ask_question(
            user=user,
            vehicle_id=vehicle_id,
            session_id=session_id,
            question="Подготовь черновик заявки.",
            draft_requested=True,
        )

    async def confirm_inspection(
        self, *, user: User, vehicle_id: str, session_id: str
    ) -> None:
        result = await self.get_diagnosis(vehicle_id, session_id)
        if (
            result.verdict.color != VerdictColor.YELLOW_PRELIMINARY
            or result.diagnosis.status != DiagnosisStatus.ANOMALY
            or result.diagnosis.anomaly_type is None
        ):
            raise TicketPolicyError(
                "Подтверждение осмотра доступно для предварительного вердикта об отклонении."
            )
        self._store.record_inspection(user.login, result.diagnosis)

    def update_draft(
        self,
        draft_id: str,
        revision: int,
        *,
        user: User,
        urgency_override: Urgency | None,
    ) -> StoredDraft:
        draft = self._draft_at_revision(draft_id, revision)
        if draft.state not in _REVISABLE_STATES:
            raise DraftConflict(
                "Отправка заявки уже начата. Срочность изменить нельзя."
            )
        edited = draft.model_copy(
            update={
                "state": TicketState.DRAFT,
                "revision": revision + 1,
                "urgency_override": urgency_override,
                "message": None,
                "payload": draft.payload.model_copy(
                    update={
                        "urgency": urgency_override or draft.recommended_urgency,
                    }
                ),
            }
        )
        return self._store.revise_draft(edited, login=user.login)

    def draft_view(self, draft: StoredDraft) -> TicketDraftView:
        return TicketDraftView(
            draft_id=draft.draft_id,
            revision=draft.revision,
            state=draft.state,
            recommended_urgency=draft.recommended_urgency,
            urgency=draft.payload.urgency,
            urgency_reason=recommend_urgency(
                draft.payload.anomaly_type, self._urgency_rules
            ).reason,
            payload=draft.payload,
        )

    async def confirm_ticket(
        self, draft_id: str, revision: int, *, user: User
    ) -> TicketConfirmation:
        draft = self._draft_at_revision(draft_id, revision)
        if draft.state not in _EDITABLE_STATES:
            return TicketConfirmation.from_draft(draft)
        vehicle_id, session_id = draft.payload.vehicle_id, draft.payload.session_id
        vehicle = self._vehicles.get_vehicle(vehicle_id)
        result = await self._diagnose(vehicle, session_id)
        validate_ticket_request(
            draft.payload,
            vehicle,
            result.diagnosis,
            matrix=self._applicability,
            thresholds=self._thresholds,
            urgency_rules=self._urgency_rules,
            cited_evidence=draft.cited_evidence,
            inspection_confirmed=result.inspection_confirmed,
            urgency_override=draft.urgency_override,
        )
        approved = (
            transition_ticket(draft, TicketState.APPROVED)
            if draft.state == TicketState.DRAFT
            else draft
        )
        sending = transition_ticket(approved, TicketState.SENDING)
        if not self._store.start_sending(sending, login=user.login):
            current = self._draft_at_revision(draft_id, revision)
            if current.state in _EDITABLE_STATES:
                raise DraftConflict("По этой проверке отправка заявки уже была начата.")
            return TicketConfirmation.from_draft(current)

        finished = transition_ticket(sending, TicketState.UNKNOWN).model_copy(
            update={"message": UNKNOWN_TICKET_MESSAGE},
        )
        try:
            ticket = await self._toir.create_ticket(sending.payload)
        except (ExternalServiceError, NotFound) as failure:
            finished = transition_ticket(sending, TicketState.FAILED).model_copy(
                update={"message": str(failure)},
            )
        else:
            if isinstance(ticket, Ticket):
                finished = transition_ticket(sending, TicketState.CREATED).model_copy(
                    update={"ticket_id": ticket.ticket_id},
                )
        finally:
            self._store.finish_sending(finished, login=user.login)
        return TicketConfirmation.from_draft(finished)

    def _draft_at_revision(self, draft_id: str, revision: int) -> StoredDraft:
        draft = self._store.get_draft(draft_id)
        if draft.revision != revision:
            raise DraftConflict(
                "Ревизия черновика устарела. Обновите карточку и подтвердите снова."
            )
        return draft

    def vehicle_history(self, vehicle_id: str) -> VehicleHistory:
        vehicle = self._vehicles.get_vehicle(vehicle_id)
        checks = tuple(
            sorted(
                vehicle.sessions, key=lambda session: session.checked_at, reverse=True
            )
        )
        tickets = self.list_tickets(vehicle_id)
        triage = assess_triage(
            vehicle, self._applicability, self._thresholds, in_repair=bool(tickets)
        )
        return VehicleHistory(
            vehicle=vehicle,
            checks=checks,
            tickets=tickets,
            triage=triage.status,
            grey_zone_score=self._thresholds.grey_zone_score,
            observation=_observe_checks(checks),
        )

    def chat_messages(
        self, vehicle_id: str, session_id: str | None
    ) -> tuple[StoredMessage, ...]:
        self._vehicles.get_vehicle(vehicle_id)
        return self._store.list_messages(vehicle_id, session_id)

    def list_tickets(self, vehicle_id: str | None = None) -> tuple[StoredTicket, ...]:
        return self._store.list_tickets(vehicle_id)

    def fleet_overview(self, *, engine_model: str | None = None) -> FleetOverview:
        in_repair = {ticket.payload.vehicle_id for ticket in self._store.list_tickets()}
        items = [
            FleetItem(
                vehicle=vehicle,
                triage=assess_triage(
                    vehicle,
                    self._applicability,
                    self._thresholds,
                    in_repair=vehicle.vehicle_id in in_repair,
                ),
                repeat_codes=_repeat_codes(vehicle),
            )
            for vehicle in self._vehicles.list_vehicles()
            if engine_model is None or vehicle.engine_model == engine_model
        ]
        items.sort(
            key=lambda item: (
                _FLEET_ORDER[item.triage.status],
                -item.triage.repeat_count,
                item.vehicle.vehicle_id,
            )
        )
        counts = dict.fromkeys(TriageStatus, 0)
        for item in items:
            counts[item.triage.status] += 1
        return FleetOverview(vehicles=tuple(items), counts=counts)

    def audit_list(self, *, limit: int = 100) -> tuple[AuditEntry, ...]:
        if limit < 1:
            raise ValueError("Количество записей журнала должно быть положительным.")
        return self._store.list_audit(limit=limit)


def _repeat_codes(vehicle: Vehicle) -> tuple[AnomalyCode, ...]:
    codes = Counter(
        check.anomaly_type
        for check in vehicle.sessions
        if check.status == DiagnosisStatus.ANOMALY and check.anomaly_type is not None
    )
    return tuple(sorted(code for code, count in codes.items() if count > 1))


def _observe_checks(checks: tuple[DiagnosticSession, ...]) -> str:
    scores = [
        check.anomaly_score
        for check in checks
        if check.status != DiagnosisStatus.CHECK_FAILED
        and check.anomaly_score is not None
    ]
    if len(scores) < 2:
        return "Для сравнения нужны две проверки с показателем отклонения."
    current, previous = scores[:2]
    before, after = str(previous).replace(".", ","), str(current).replace(".", ",")
    if current == previous:
        return (
            f"В двух последних проверках с результатом показатель одинаковый ({after})."
        )
    return f"В двух последних проверках с результатом показатель изменился с {before} до {after}."
