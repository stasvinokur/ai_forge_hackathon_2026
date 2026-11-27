"""Сценарии диагностики, чата, заявок и обзора парка."""

from collections import Counter
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing, suppress
from time import monotonic
from typing import Literal

from pydantic import BaseModel, JsonValue

from mechanic.application.agent import Agent, AgentEvent
from mechanic.application.agent.events import VerdictSnapshot, evidence_citations
from mechanic.application.agent.trace import TurnTrace
from mechanic.application.errors import (
    UNKNOWN_TICKET_MESSAGE,
    ContractError,
    DraftConflict,
    ExternalServiceError,
    InspectionConflict,
    NotFound,
)
from mechanic.application.ports import (
    DiagnosticsPort,
    LLMUsage,
    MechanicStore,
    ToirPort,
    VehicleRepo,
)
from mechanic.application.records import (
    AuditEntry,
    CheckContext,
    StoredDraft,
    StoredMessage,
    StoredTicket,
    VehicleTickets,
)
from mechanic.application.use_cases.delay_costs import DelayCostService, FleetDelayCost
from mechanic.application.vehicle_checks import resolve_check
from mechanic.application.vehicle_memory import (
    RESUME_EXCHANGES,
    VehicleResume,
    is_resume_question,
    vehicle_resume,
)
from mechanic.domain.models import (
    AnomalyCode,
    DiagnosisStatus,
    DiagnosticSession,
    NonEmptyText,
    Reference,
    Ticket,
    TicketDraft,
    TicketState,
    Urgency,
    User,
    Vehicle,
    VerdictColor,
)
from mechanic.domain.parts import PartDetails, PartsKits
from mechanic.domain.rules.applicability import ApplicabilityMatrix
from mechanic.domain.rules.injection import sanitize_diagnosis
from mechanic.domain.rules.privacy import JournalRedactor
from mechanic.domain.rules.ticket_policy import (
    TicketBlockReason,
    TicketPolicyError,
    UrgencyPolicy,
    recommend_urgency,
    ticket_availability,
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


class DiagnosisResult(CheckContext, frozen=True):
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


class TicketReferenceView(Reference, frozen=True):
    doc_id: str


class TicketPartView(PartDetails, frozen=True):
    from_kit: bool
    selected: bool
    condition: NonEmptyText | None


class TicketDraftView(TicketDraft, frozen=True):
    revision: int
    recommended_urgency: Urgency
    urgency: Urgency
    urgency_reason: str
    references_ui: tuple[TicketReferenceView, ...]
    parts_ui: tuple[TicketPartView, ...]


class SessionDraftView(TicketDraftView, frozen=True):
    ticket_id: str | None
    message: str | None


class SessionState(BaseModel, frozen=True):
    verdict: VerdictSnapshot | None
    injection_detected: bool
    inspection_confirmed: bool
    ticket_allowed: bool
    ticket_block_reason: TicketBlockReason | None
    draft: SessionDraftView | None
    obsolete_draft_id: str | None = None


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
    delay_cost: FleetDelayCost | None
    tickets: VehicleTickets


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
        urgency_rules: UrgencyPolicy,
        parts_kits: PartsKits | None = None,
        delay_costs: DelayCostService | None = None,
        journal_redactor: JournalRedactor | None = None,
    ) -> None:
        self._vehicles = vehicles
        self._diagnostics = diagnostics
        self._agent = agent
        self._toir = toir
        self._store = store
        self._applicability = applicability
        self._thresholds = thresholds
        self._urgency_rules = urgency_rules
        self._parts_kits = parts_kits or {}
        self._delay_costs = delay_costs
        self._journal_redactor = journal_redactor or JournalRedactor()
        self._announced_checks: dict[
            tuple[str, str, str], tuple[CheckContext, bool]
        ] = {}

    async def get_diagnosis(self, vehicle_id: str, session_id: str) -> DiagnosisResult:
        vehicle, _ = resolve_check(self._vehicles, vehicle_id, session_id)
        result = await self._diagnose(vehicle, session_id)
        self._store.save_check(result)
        return result

    def validate_chat_selection(self, vehicle_id: str, session_id: str | None) -> None:
        if session_id is None:
            self._vehicles.get_vehicle(vehicle_id)
        else:
            resolve_check(self._vehicles, vehicle_id, session_id)

    def session_state(self, vehicle_id: str, session_id: str) -> SessionState:
        vehicle, session = resolve_check(self._vehicles, vehicle_id, session_id)
        check = self._stored_check(vehicle, session_id)
        inspected = self._store.has_confirmed_inspection(vehicle_id, session_id)
        diagnosis = check.diagnosis if check is not None else session
        verdict = (
            check.verdict
            if check is not None
            else assess_verdict(vehicle, session, self._applicability, self._thresholds)
        )
        allowed, reason = ticket_availability(
            vehicle,
            diagnosis,
            verdict,
            self._applicability,
            inspection_confirmed=inspected,
        )
        draft = self._store.latest_draft(vehicle_id, session_id)
        obsolete_draft_id = None
        if draft is not None and draft.state == TicketState.DRAFT:
            try:
                self._validate_draft_text(draft, vehicle)
            except TicketPolicyError:
                obsolete_draft_id = draft.draft_id
                draft = None
        return SessionState(
            verdict=VerdictSnapshot.from_check(check, inspected)
            if check is not None
            else None,
            injection_detected=check is not None and check.injection_detected,
            inspection_confirmed=inspected,
            ticket_allowed=allowed,
            ticket_block_reason=reason,
            draft=SessionDraftView(
                **self.draft_view(draft).model_dump(),
                ticket_id=draft.ticket_id,
                message=draft.message,
            )
            if draft is not None
            else None,
            obsolete_draft_id=obsolete_draft_id,
        )

    def _stored_check(self, vehicle: Vehicle, session_id: str) -> CheckContext | None:
        check = self._store.get_check(vehicle.vehicle_id, session_id)
        if check is None:
            return None
        verdict = assess_verdict(vehicle, check.diagnosis, self._applicability, self._thresholds)
        return check.model_copy(update={"verdict": verdict})

    async def _diagnose(self, vehicle: Vehicle, session_id: str) -> DiagnosisResult:
        vehicle_id = vehicle.vehicle_id
        raw = await self._diagnostics.diagnose(vehicle_id, session_id)
        if (raw.vehicle_id, raw.session_id) != (vehicle_id, session_id):
            raise ContractError("Сервис диагностики вернул результат другой проверки.")
        diagnosis, detected = sanitize_diagnosis(raw)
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
        trace = TurnTrace(self._journal_redactor)
        vehicle = None
        with suppress(NotFound):
            vehicle = self._vehicles.get_vehicle(vehicle_id)
        inspection_confirmed = (
            session_id is not None
            and self._store.has_confirmed_inspection(vehicle_id, session_id)
        )
        check_key = (vehicle_id, session_id) if session_id is not None else None
        announcement_key = (user.login, *check_key) if check_key is not None else None
        cached_check = (
            self._stored_check(vehicle, session_id)
            if vehicle is not None and session_id is not None
            else None
        )
        previous = (
            self._announced_checks.get(announcement_key) if announcement_key else None
        )
        tools: list[JsonValue] = []
        evidence: list[JsonValue] = []
        answer: dict[str, JsonValue] | None = None
        parts_offers: dict[str, JsonValue] = {}
        done: AgentEvent | None = None
        usage: LLMUsage | None = None
        draft_id: JsonValue = None
        error: JsonValue = None
        error_detail: str | None = None

        def record_usage(current: LLMUsage) -> None:
            nonlocal usage
            usage = current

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
                    on_usage=record_usage,
                    trace=trace,
                )
            ) as events:
                async for event in events:
                    if event.event == "done":
                        trace.event(event)
                        done = event
                        error_detail = event.error_detail
                        break
                    if event.event == "tool_started":
                        tools.append(event.data["tool"])
                    elif event.event == "verdict" and event.check is not None:
                        if event.check != cached_check:
                            self._store.save_check(event.check)
                        if announcement_key is not None:
                            self._announced_checks[announcement_key] = (
                                event.check,
                                inspection_confirmed,
                            )
                    elif event.event == "ticket_draft":
                        draft = self._store.save_draft(
                            TicketDraft.model_validate(event.data),
                            login=user.login,
                            inspection_confirmed=inspection_confirmed,
                            cited_evidence=event.cited_evidence,
                            parts=event.draft_parts,
                        )
                        draft_id = draft.draft_id
                        evidence.extend(evidence_citations(draft.cited_evidence))
                        event = AgentEvent(
                            "ticket_draft",
                            self.draft_view(draft).model_dump(mode="json"),
                        )
                    elif event.event == "parts_offers":
                        designation = event.data["designation"]
                        assert isinstance(designation, str)
                        parts_offers[designation] = event.data
                    elif event.event == "answer":
                        answer = event.data
                        if parts_offers:
                            answer = {
                                **answer,
                                "parts_offers": list(parts_offers.values()),
                            }
                        citations = answer.get("citations")
                        if isinstance(citations, list):
                            evidence.extend(
                                item for item in citations if item not in evidence
                            )
                    elif event.event == "error":
                        error = event.data.get("message")
                    trace.event(event)
                    yield event
        except Exception as failure:
            error = "Внутренняя ошибка обработки запроса."
            error_detail = type(failure).__name__
            trace.action("error", {"message": error, "type": error_detail})
            raise
        finally:
            if done is None:
                trace.action("interrupted", {"message": "Обработка запроса прервана."})
            is_resume = (
                not draft_requested and is_resume_question(question)
                if answer is None
                else answer.get("source") == "vehicle_memory"
            )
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
                    "garage_no": vehicle.garage_no if vehicle else None,
                    "engine_model": vehicle.engine_model if vehicle else None,
                    "round_count": trace.round_count,
                    "tool_count": trace.tool_count,
                    "model_failed": trace.failed,
                    "draft_id": draft_id,
                    "ticket_id": None,
                    "tokens_in": usage.prompt if usage is not None else None,
                    "tokens_out": usage.completion if usage is not None else None,
                    "cached_tokens": usage.cached_tokens if usage is not None else None,
                    "cost": str(usage.cost)
                    if usage is not None and usage.cost is not None
                    else None,
                    "latency_ms": round((monotonic() - started) * 1000, 3),
                    "error": error,
                    "error_detail": error_detail,
                    "interrupted": done is None,
                },
                turn_kind="resume" if is_resume else "exchange",
                trace=trace.dump(),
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
        vehicle, _ = resolve_check(self._vehicles, vehicle_id, session_id)
        result = await self._diagnose(vehicle, session_id)
        allowed, reason = ticket_availability(
            vehicle,
            result.diagnosis,
            result.verdict,
            self._applicability,
            inspection_confirmed=True,
        )
        if reason == TicketBlockReason.INAPPLICABLE:
            raise InspectionConflict(reason)
        if not allowed:
            raise TicketPolicyError(reason)
        if result.verdict.color != VerdictColor.YELLOW_PRELIMINARY:
            raise TicketPolicyError(
                "Подтверждение осмотра доступно для предварительного вердикта об отклонении."
            )
        self._store.record_inspection(user.login, result.diagnosis)
        if self._store.get_check(vehicle_id, session_id) is not None:
            self._store.save_check(result)

    def update_draft(
        self,
        draft_id: str,
        revision: int,
        *,
        user: User,
        urgency_override: Urgency | None | Literal["unchanged"] = "unchanged",
        spare_parts: Sequence[str] | None = None,
    ) -> StoredDraft:
        draft = self._draft_at_revision(draft_id, revision)
        if spare_parts is not None and draft.state != TicketState.DRAFT:
            raise DraftConflict(
                "После подтверждения заявки состав деталей изменить нельзя."
            )
        if draft.state not in _REVISABLE_STATES:
            raise DraftConflict(
                "Отправка заявки уже начата. Срочность изменить нельзя."
            )
        if urgency_override == "unchanged":
            if spare_parts is None:
                raise TicketPolicyError(
                    "Укажите срочность или детали для изменения черновика."
                )
            urgency_override = draft.urgency_override
        payload = (
            draft.parts.select(draft.payload, spare_parts)
            if spare_parts is not None
            else draft.payload
        )
        edited = draft.model_copy(
            update={
                "state": TicketState.DRAFT,
                "revision": revision + 1,
                "urgency_override": urgency_override,
                "message": None,
                "payload": payload.model_copy(
                    update={
                        "urgency": urgency_override or draft.recommended_urgency,
                    }
                ),
            }
        )
        return self._store.revise_draft(
            edited, login=user.login, expected_state=draft.state
        )

    def draft_view(self, draft: StoredDraft) -> TicketDraftView:
        doc_ids = {
            ref: chunk.doc_id
            for chunk in draft.cited_evidence
            for ref in chunk.references
        }
        selected = set(draft.payload.spare_parts)
        check = self._store.get_check(draft.payload.vehicle_id, draft.payload.session_id)
        return TicketDraftView(
            draft_id=draft.draft_id,
            revision=draft.revision,
            state=draft.state,
            recommended_urgency=draft.recommended_urgency,
            urgency=draft.payload.urgency,
            urgency_reason=recommend_urgency(
                draft.payload.anomaly_type,
                self._urgency_rules,
                anomaly_score=check.diagnosis.anomaly_score if check is not None else None,
                preliminary=check is not None and check.verdict.color == VerdictColor.YELLOW_PRELIMINARY,
                saved_urgency=draft.recommended_urgency,
            ).reason,
            payload=draft.payload,
            references_ui=tuple(
                TicketReferenceView(
                    manual=ref.manual, pdf_page=ref.pdf_page, doc_id=doc_ids[ref]
                )
                for ref in draft.payload.references
            ),
            parts_ui=tuple(
                TicketPartView(
                    **item.model_dump(exclude={"manual", "preselect"}),
                    selected=item.designation in selected,
                )
                for item in draft.parts.items
            ),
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
        self._store.save_check(result)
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
            recommended_urgency=draft.recommended_urgency,
            kit=self._parts_kits.get(
                (vehicle.engine_model, draft.payload.anomaly_type), ()
            ),
        )
        self._validate_draft_text(draft, vehicle)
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

    def _validate_draft_text(self, draft: StoredDraft, vehicle: Vehicle) -> None:
        cited_references = set(draft.payload.references)
        instructions = tuple(
            evidence
            for evidence in draft.cited_evidence
            if cited_references.intersection(evidence.references)
        )
        self._agent.validate_ticket_text(
            vehicle.engine_model,
            draft.payload.anomaly_type,
            draft.payload.conclusion,
            draft.payload.operations,
            instructions,
        )

    def _draft_at_revision(self, draft_id: str, revision: int) -> StoredDraft:
        draft = self._store.get_draft(draft_id)
        resolve_check(
            self._vehicles, draft.payload.vehicle_id, draft.payload.session_id
        )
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

    def resume(self, vehicle_id: str) -> VehicleResume:
        vehicle = self._vehicles.get_vehicle(vehicle_id)
        return vehicle_resume(self._store, vehicle, RESUME_EXCHANGES)

    def chat_messages(
        self, vehicle_id: str, session_id: str | None
    ) -> tuple[StoredMessage, ...]:
        self.validate_chat_selection(vehicle_id, session_id)
        messages = self._store.list_messages(vehicle_id, session_id)
        if not any(message.answer and "manufacturer_contact" in message.answer for message in messages):
            return messages
        engine = self._vehicles.get_vehicle(vehicle_id).engine_model
        contact = self._agent.manufacturer_contact(engine)
        restored = []
        for message in messages:
            answer = message.answer
            saved = answer.get("manufacturer_contact") if answer else None
            if answer is not None and isinstance(saved, dict):
                # Общий фильтр истории скрывает email. Восстанавливаем только
                # подтверждённую публичную цитату с той же страницей и чанком.
                visible = contact if contact and saved.get("citation") == contact["citation"] else None
                message = message.model_copy(
                    update={"answer": {**answer, "manufacturer_contact": visible}}
                )
            restored.append(message)
        return tuple(restored)

    def list_tickets(self, vehicle_id: str | None = None) -> tuple[StoredTicket, ...]:
        return self._store.list_tickets(vehicle_id)

    def fleet_overview(
        self, *, engine_model: str | None = None, include_delay_costs: bool = True
    ) -> FleetOverview:
        tickets = self._store.vehicle_tickets()
        empty = VehicleTickets()
        items = [
            self._fleet_item(
                vehicle,
                tickets.get(vehicle.vehicle_id, empty),
                include_delay_costs=include_delay_costs,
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

    def _fleet_item(
        self, vehicle: Vehicle, tickets: VehicleTickets, *, include_delay_costs: bool
    ) -> FleetItem:
        triage = assess_triage(
            vehicle,
            self._applicability,
            self._thresholds,
            in_repair=bool(tickets.ticket_ids),
        )
        delay_cost = None
        if (
            include_delay_costs
            and self._delay_costs is not None
            and triage.status
            in (
                TriageStatus.QUARANTINE,
                TriageStatus.ATTENTION,
            )
        ):
            # При совпадении времени triage берёт последнюю запись с этим временем.
            latest = max(
                reversed(vehicle.sessions),
                key=lambda check: check.checked_at,
                default=None,
            )
            if (
                latest is not None
                and latest.status == DiagnosisStatus.ANOMALY
                and latest.anomaly_type is not None
            ):
                delay_cost = self._delay_costs.for_fleet(
                    latest.anomaly_type, vehicle.engine_model
                )
        return FleetItem(
            vehicle=vehicle,
            triage=triage,
            repeat_codes=_repeat_codes(vehicle),
            delay_cost=delay_cost,
            tickets=tickets,
        )

    def audit_list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        vehicle_id: str | None = None,
        event: str | None = None,
    ) -> tuple[AuditEntry, ...]:
        if limit < 1:
            raise ValueError("Количество записей журнала должно быть положительным.")
        if offset < 0:
            raise ValueError("Смещение в журнале должно быть неотрицательным.")
        return self._store.list_audit(
            limit=limit, offset=offset, vehicle_id=vehicle_id, event=event
        )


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
