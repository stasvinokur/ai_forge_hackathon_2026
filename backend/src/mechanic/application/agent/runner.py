"""Цикл инструментария и проверки ответа для одного хода."""

import json
import re
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Callable,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field, replace
from decimal import Decimal
from uuid import uuid4

from pydantic import JsonValue, ValidationError

from mechanic.application.agent.trace import TurnTrace
from mechanic.application.errors import ContractError, ExternalServiceError, NotFound
from mechanic.application.knowledge import (
    FaultTerms,
    KnowledgeSearchPort,
    ManualPagePort,
    ManufacturerContact,
)
from mechanic.application.parts import DraftPart, DraftParts, find_part
from mechanic.application.ports import (
    DiagnosticsPort,
    LLMMessage,
    LLMPort,
    LLMRequestError,
    LLMResult,
    LLMTool,
    LLMToolCall,
    LLMUnavailableError,
    LLMUsage,
    MechanicStore,
    PartsSearchPort,
    VehicleRepo,
)
from mechanic.application.records import (
    CheckContext,
    PartsOffer,
    PartsOffers,
    answer_text,
)
from mechanic.application.vehicle_checks import resolve_check
from mechanic.application.vehicle_memory import (
    DEFAULT_MEMORY_EXCHANGES,
    DEFAULT_MEMORY_MAX_CHARS,
    VehicleResume,
    is_resume_question,
    memory_for_prompt,
    resume_answer,
    vehicle_resume,
)
from mechanic.domain.models import (
    Diagnosis,
    DiagnosisStatus,
    DiagnosticSession,
    Evidence,
    Role,
    TicketDraft,
    TicketRequest,
    User,
    Vehicle,
    VerdictColor,
)
from mechanic.domain.norms import Norm, ProcedureCondition
from mechanic.domain.parts import KitPart, PartsKits
from mechanic.domain.prices import normalize_designation
from mechanic.domain.rules.answer_status import AnswerStatus, resolve_answer_status
from mechanic.domain.rules.applicability import ApplicabilityMatrix, check_applicability
from mechanic.domain.rules.injection import sanitize_diagnosis, sanitize_external_text
from mechanic.domain.rules.numbers import extract_quantities
from mechanic.domain.rules.privacy import JournalRedactor, mask_sensitive_text
from mechanic.domain.rules.ticket_policy import (
    TicketBlockReason,
    TicketPolicyError,
    UrgencyPolicy,
    build_ticket_request,
    missing_instruction_message,
    supported_spare_parts,
    ticket_availability,
)
from mechanic.domain.rules.triage import (
    RERECORD_RECOMMENDATION,
    TriageThresholds,
    assess_verdict,
)
from mechanic.domain.rules.verifier import verify_answer

from .answer_sections import (
    SIMPLIFIED_STEP_COUNT,
    SIMPLIFIED_STEP_LIMIT,
    CheckedSections,
    check_sections,
    documentation_next_step,
    operation_excerpts,
    verdict_observation,
    with_check_norms,
)
from .events import AgentEvent, VerdictSnapshot, evidence_citations
from .norm_conflicts import (
    SourcedCondition,
    SourcedNorm,
    conflict_text,
    matching_quote,
    norm_conflicts,
    procedure_conflict,
    requested_bearing_parameter,
    requested_procedure_parameter,
    source_quote,
    sourced_norms,
)
from .operation import (
    RELEASE_RECOMMENDATION,
    MovementMode,
    asks_about_operation,
    movement_modes,
    operation_rules,
    split_statements,
    unsupported_release_prohibition,
    with_source_mode,
)
from .procedures import Prescription, ProcedureActions
from .prompts import MEMORY_PROMPT, SYSTEM_PROMPT
from .refusal import (
    FAULT_CODE,
    INSUFFICIENT_DATA,
    LOW_RELEVANCE,
    OPERATION_DATA_MISSING,
    REFERRAL,
    TOWING_DATA_MISSING,
    ComponentAnswer,
    Refusal,
    RefusalPolicy,
    reports_missing_information,
)
from .tools import (
    DIRECT_FINAL_ANSWER,
    FINAL_ANSWER,
    TOOL_SCHEMAS,
    TOOLS,
    AnswerSections,
    DraftTicketArgs,
    FinalAnswerArgs,
    GetDiagnosisArgs,
    ReadPageArgs,
    SearchManualArgs,
    SearchPartsArgs,
    ToolArgs,
    validation_detail,
)

_MAX_ROUNDS = 6
_DRAFT_REQUEST = re.compile(
    r"(?:^|[.!?]\s+|\s+и\s+)(?:пожалуйста,?\s+|(?:можешь|можете)\s+)?"
    r"(?:(?:созда(?:й(?:те)?|ть)|подготов(?:ь(?:те)?|ить)|оформ(?:и(?:те)?|ить)|"
    r"сдела(?:й(?:те)?|ть))(?:,?\s+пожалуйста,?)?\s+(?:черновик\s+)?заявк[уи]|"
    r"(?:нужна|нужен)\s+(?:черновик\s+)?заявк[аи])(?=\s*[.!?,;]|\s*$|\s+(?:на|по|для)\b)",
    re.IGNORECASE,
)
_DIAGNOSIS_REQUEST = re.compile(
    r"\b(?:результат\w*\s+(?:диагностик|проверк)\w*|"
    r"(?:объясни\w*|расшифруй\w*|разбери\w*|покажи\w*)\s+(?:эту\s+)?"
    r"(?:диагностик|проверк|диагноз|вердикт)\w*|проверь\w*\s+машину)\b",
    re.IGNORECASE,
)
_EXPLICIT_DIAGNOSIS = re.compile(
    r"получить\s+результат\s+диагностики[.!?]?", re.IGNORECASE
)
_REFERENCE_CONDITION = re.compile(
    r"\b(?:при\s+как(?:ом|ой|их)|како[ея])\s+"
    r"(?:давлени\w*|температур\w*|частот\w*|оборот\w*|момент\w*)\b|"
    r"\bкогда\s+(?:\w+\s+){0,3}(?:ламп\w*|сигнал\w*)\b",
    re.IGNORECASE,
)
_QUICK_QUESTION = re.compile(
    r"(?:почему\s+(?:это\s+)?опасно|чем\s+(?:это|отклонение)\s+(?:опасно|грозит)|"
    r"какие\s+(?:тут\s+)?риски|(?:какой\s+)?момент\s+затяжки|"
    r"(?:как|что)\s+(?:это\s+)?(?:проверить|осмотреть)(?:\s+(?:этот узел|сначала|в первую очередь))?|"
    r"с чего (?:начать|начинать)(?:\s+(?:проверку|осмотр|диагностику))?)[?.!\s]*",
    re.IGNORECASE,
)
_SIMPLIFIED = "Помощник работает в упрощённом режиме."
_PARTS_UNAVAILABLE = "Поиск запчастей сейчас недоступен"
_REPAIR_ONLY = (
    "Заявка — на ремонтные работы. Проверку и осмотр оставьте механику в ответе чек-листом."
)


@dataclass(frozen=True, slots=True)
class TurnContext:
    vehicle: Vehicle
    session: DiagnosticSession | None
    login: str
    role: Role

    @property
    def engine(self) -> str:
        return self.vehicle.engine_model

    @property
    def session_id(self) -> str | None:
        return self.session.session_id if self.session else None


@dataclass(slots=True)
class _Turn:
    context: TurnContext
    draft_requested: bool
    inspection_confirmed: bool
    diagnostic: bool
    operational: bool
    explicit_diagnosis: bool
    question: str
    on_usage: Callable[[LLMUsage], None] | None
    trace: TurnTrace | None = None
    evidence: dict[str, Evidence] = field(default_factory=dict)
    manual_quotes: dict[str, Evidence] = field(default_factory=dict)
    parts_citations: dict[str, Evidence] = field(default_factory=dict)
    parts_unavailable: bool = False
    check: CheckContext | None = None
    diagnosis_data: dict[str, JsonValue] | None = None
    low_relevance: bool = False
    latest_search: tuple[Evidence, ...] = ()
    history_read: bool = False
    draft: TicketDraft | None = None
    rounds: int = 0
    diagnosis_attempted: bool = False
    usage: LLMUsage = field(default_factory=lambda: LLMUsage(0, 0, 0, Decimal(0)))
    error_details: list[str] = field(default_factory=list)

    @property
    def diagnosis(self) -> Diagnosis | None:
        return self.check.diagnosis if self.check is not None else None


@dataclass(frozen=True, slots=True)
class _ToolResult:
    data: JsonValue
    events: tuple[AgentEvent, ...] = ()
    answer: AgentEvent | Refusal | None = None


class _ToolRejected(ValueError):
    """Инструмент отклонил вызов по аргументам или правилам хода."""


class Agent:
    def __init__(
        self,
        *,
        vehicles: VehicleRepo,
        diagnostics: DiagnosticsPort,
        knowledge: KnowledgeSearchPort,
        pages: ManualPagePort,
        llm: LLMPort,
        manuals_by_engine: Mapping[str, frozenset[str]],
        applicability: ApplicabilityMatrix,
        fault_terms: Mapping[str, FaultTerms],
        procedure_actions: ProcedureActions,
        thresholds: TriageThresholds,
        urgency_rules: UrgencyPolicy,
        norms: Sequence[Norm | ProcedureCondition] = (),
        manufacturer_contacts: Mapping[str, ManufacturerContact] | None = None,
        parts_kits: PartsKits | None = None,
        refusal_policy: RefusalPolicy | None = None,
        parts_search: PartsSearchPort | None = None,
        store: MechanicStore | None = None,
        memory_exchanges: int = DEFAULT_MEMORY_EXCHANGES,
        memory_max_chars: int = DEFAULT_MEMORY_MAX_CHARS,
        journal_redactor: JournalRedactor | None = None,
    ) -> None:
        self._vehicles = vehicles
        self._diagnostics = diagnostics
        self._knowledge = knowledge
        self._pages = pages
        self._llm = llm
        self._manuals_by_engine = manuals_by_engine
        self._applicability = applicability
        self._fault_terms = fault_terms
        self._procedure_actions = procedure_actions
        self._thresholds = thresholds
        self._urgency_rules = urgency_rules
        self._norms = tuple(norm for norm in norms if isinstance(norm, Norm))
        self._procedure_conditions = tuple(
            norm for norm in norms if isinstance(norm, ProcedureCondition)
        )
        self._manufacturer_contacts = manufacturer_contacts or {}
        self._parts_kits = parts_kits or {}
        self._refusal_policy = refusal_policy or RefusalPolicy()
        self._parts_search = parts_search
        self._store = store
        self._memory_exchanges = memory_exchanges
        self._memory_max_chars = memory_max_chars
        self._journal_redactor = journal_redactor or JournalRedactor()

    async def run_turn(
        self,
        *,
        user: User,
        vehicle_id: str,
        session_id: str | None,
        question: str,
        draft_requested: bool = False,
        inspection_confirmed: bool = False,
        cached_check: CheckContext | None = None,
        announce_check: bool = True,
        on_usage: Callable[[LLMUsage], None] | None = None,
        trace: TurnTrace | None = None,
    ) -> AsyncGenerator[AgentEvent]:
        """Принимает пользователя и выбор машины от сценария приложения.

        Флаги выставляет сценарий по явному действию пользователя и сохранённому
        подтверждению осмотра для выбранной проверки соответственно.
        """
        try:
            vehicle, session = (
                (self._vehicles.get_vehicle(vehicle_id), None)
                if session_id is None
                else resolve_check(self._vehicles, vehicle_id, session_id)
            )
        except NotFound as error:
            yield AgentEvent("error", {"message": str(error)})
            yield _done(0, LLMUsage(0, 0, 0, Decimal(0)))
            return

        question = self._journal_redactor.text(question)
        draft_requested = draft_requested or _requests_draft(question)
        operational = asks_about_operation(question)
        turn = _Turn(
            TurnContext(vehicle, session, user.login, user.role),
            draft_requested,
            inspection_confirmed,
            draft_requested
            or (not operational and bool(_DIAGNOSIS_REQUEST.search(question))),
            operational,
            bool(_EXPLICIT_DIAGNOSIS.fullmatch(question.strip())),
            question,
            on_usage,
            trace,
        )
        if on_usage is not None:
            on_usage(turn.usage)
        resume = (
            vehicle_resume(self._store, vehicle, self._memory_exchanges)
            if self._store is not None
            else VehicleResume(exchanges=(), open_drafts=(), tickets=())
        )
        if not (draft_requested or operational) and is_resume_question(question):
            event = _direct_answer(resume_answer(resume))
            yield replace(
                event,
                data={
                    **event.data,
                    "status": AnswerStatus.ANSWERED,
                    "nearest": [],
                    "source": "vehicle_memory",
                },
            )
            yield _done(turn.rounds, turn.usage)
            return
        memory = memory_for_prompt(resume, self._memory_max_chars)
        try:
            try:
                async for event in self._run(
                    turn, question, cached_check, announce_check, memory
                ):
                    yield self._publish(turn, event)
            except LLMRequestError as error:
                unavailable = isinstance(error, LLMUnavailableError)
                if unavailable or (
                    turn.explicit_diagnosis
                    and turn.check is None
                    and not turn.diagnosis_attempted
                ):
                    async for event in self._fallback(turn, question):
                        yield self._publish(turn, event)
                if not unavailable:
                    raise
        except (ExternalServiceError, NotFound) as error:
            yield AgentEvent("error", {"message": str(error)})
        yield _done(turn.rounds, turn.usage, turn.error_details)

    def _numeric_engine_refusal(self, turn: _Turn, text: str) -> Refusal | None:
        if not extract_quantities(text):
            return None
        return self._refusal_policy.check_engine(
            text, turn.context.engine, self._manuals_by_engine
        )

    def _publish(self, turn: _Turn, event: AgentEvent) -> AgentEvent:
        if event.event != "answer":
            return event
        sections = event.data["sections"]
        assert isinstance(sections, dict)
        text = answer_text(sections)
        if REFERRAL.search(text):
            event = self._refusal_answer(turn, INSUFFICIENT_DATA)
        elif refusal := self._numeric_engine_refusal(turn, text):
            event = self._refusal_answer(turn, refusal)
        else:
            event = _with_parts_context(turn, event)
        event = _with_answer_status(turn, event)
        if (
            turn.diagnostic
            and turn.check is not None
            and turn.check.verdict.rerecord_recommended
        ):
            sections = event.data["sections"]
            assert isinstance(sections, dict)
            key = "observations" if event.data["kind"] == "diagnostic" else "answer"
            existing = str(sections.get(key, ""))
            sections[key] = "\n\n".join(
                filter(None, (RERECORD_RECOMMENDATION, existing))
            )
        if event.data["status"] in (AnswerStatus.NOT_FOUND, AnswerStatus.CONFLICT):
            contact = self.manufacturer_contact(turn.context.engine)
            if contact is not None:
                citations = event.data["citations"]
                assert isinstance(citations, list)
                citation = contact["citation"]
                if citation not in citations:
                    citations.append(citation)
                event.data["manufacturer_contact"] = contact
        return event

    def manufacturer_contact(self, engine: str) -> dict[str, JsonValue] | None:
        allowed_docs = self._manuals_by_engine.get(engine, frozenset())
        for doc_id, contact in self._manufacturer_contacts.items():
            if doc_id not in allowed_docs:
                continue
            for item in self._page_evidence(engine, doc_id, contact.page):
                if item.chunk_id != contact.chunk_id:
                    continue
                excerpt = source_quote(item, contact.quote)
                if excerpt is None:
                    continue
                return {
                    "organization": contact.organization,
                    "quote": " ".join(excerpt.split()),
                    "citation": evidence_citations(
                        (item.model_copy(update={"pdf_pages": (contact.page,)}),)
                    )[0],
                }
        return None

    async def _run(
        self,
        turn: _Turn,
        question: str,
        cached_check: CheckContext | None,
        announce_check: bool,
        memory: str,
    ) -> AsyncIterator[AgentEvent]:
        context = turn.context
        refusal = self._refusal_policy.check_question(
            question,
            context.engine,
            self._manuals_by_engine,
            self._applicability,
            self._fault_terms,
        )
        if isinstance(refusal, ComponentAnswer):
            ref = refusal.reference
            evidence = self._read_page(turn, ref.doc_id, ref.page)
            if evidence:
                yield _direct_answer(refusal.message, evidence)
            else:
                yield self._refusal_answer(turn, INSUFFICIENT_DATA)
            return
        if refusal is not None:
            yield self._refusal_answer(turn, refusal)
            return

        if cached_check is not None:
            check = cached_check.diagnosis
            if (check.vehicle_id, check.session_id) != (
                context.vehicle.vehicle_id,
                context.session_id,
            ):
                raise ContractError("Предыдущий результат относится к другой проверке.")
            outcome = self._use_check(
                turn,
                cached_check,
                announce=(announce_check or turn.explicit_diagnosis)
                and turn.diagnostic,
            )
            for event in outcome.events:
                yield event
            if outcome.answer is not None:
                yield self._outcome_answer(turn, outcome.answer)
                return

        if not (turn.diagnostic or turn.operational) and (
            conflict := self._procedure_conflict(turn, question)
            or self._bearing_conflict(turn, question)
        ):
            yield conflict
            return

        if (
            turn.operational
            and not turn.draft_requested
            and operation_rules(context.engine, question, None)
        ):
            yield self._operation_answer(turn, question)
            return

        session = context.session_id or "не выбрана"
        draft_access = (
            "разрешён по просьбе механика" if turn.draft_requested else "не запрошен"
        )
        kind = "diagnostic" if turn.diagnostic and context.session_id else "direct"
        final_tool = FINAL_ANSWER if kind == "diagnostic" else DIRECT_FINAL_ANSWER
        sections = (
            "заполни sections.observations и нужные диагностические разделы"
            if kind == "diagnostic"
            else "заполни только sections.answer и начни с ответа на вопрос"
        )
        instructions = (
            f"Вид ответа на этот ход — {kind}, {sections}. "
            "В ответе используй только строки источника для двигателя машины. "
            "Не упоминай другие двигатели, даже если они перечислены рядом в руководстве."
        )
        reference_question = not (turn.operational or turn.diagnostic) and bool(
            _REFERENCE_CONDITION.search(question)
        )
        if turn.operational and not turn.draft_requested:
            instructions += (
                " Это вопрос о перемещении машины. Укажи operation_decision=true."
            )
        elif reference_question:
            instructions += (
                " Механик спрашивает справочное значение или условие из руководства. "
                "Ответь по источнику. Результат выбранной проверки для этого не нужен."
            )
        system_prompt = (
            f"{SYSTEM_PROMPT}\nМашина: {context.vehicle.vehicle_id}. Двигатель: {context.engine}. "
            f"Сессия: {session}. Черновик: {draft_access}.\n{instructions}"
        )
        messages: list[LLMMessage] = [
            _system_message(system_prompt, memory, turn.diagnosis_data),
            {
                "role": "user",
                "content": f"{memory}\n\nТекущий вопрос механика:\n{question}"
                if memory
                else question,
            },
        ]
        tools = tuple(
            final_tool if tool.name == FINAL_ANSWER.name else tool
            for tool in TOOLS
            if (tool.name != "draft_ticket" or turn.draft_requested)
            and (tool.name != "search_parts" or self._parts_search is not None)
            and (tool.name != "get_diagnosis" or not reference_question)
        )
        # Последний раунд оставляем для исправления чисел. В предпоследнем
        # просим финальный ответ, даже если модель хотела продолжить поиск.
        while turn.rounds < _MAX_ROUNDS - 1:
            if (
                turn.rounds
                and turn.explicit_diagnosis
                and turn.check is None
                and not turn.diagnosis_attempted
                and context.session_id is not None
            ):
                # Явная команда должна показать вердикт, даже если модель не вызвала ML.
                yield AgentEvent("tool_started", {"tool": "get_diagnosis"})
                outcome = await self._diagnose(turn, context.session_id)
                if turn.trace:
                    turn.trace.action(
                        "tool_result", {"tool": "get_diagnosis", "result": outcome.data}
                    )
                for event in outcome.events:
                    yield event
                if outcome.answer is not None:
                    yield self._outcome_answer(turn, outcome.answer)
                    return
                messages[0] = _system_message(system_prompt, memory, turn.diagnosis_data)
            final_only = turn.rounds == _MAX_ROUNDS - 2
            if final_only:
                messages.append(
                    {
                        "role": "user",
                        "content": "Поиск завершён. Сейчас вызови только final_answer с итогом по найденным фрагментам.",
                    }
                )
                result = await self._chat(
                    turn, messages, (final_tool,), final_tool.name
                )
            else:
                result = await self._chat(turn, messages, tools)
            if not result.tool_calls:
                messages.append(
                    {
                        "role": "user",
                        "content": "Продолжи работу инструментами. Заверши через final_answer.",
                    }
                )
                continue

            messages.append(
                {
                    "role": "assistant",
                    "content": result.content,
                    "tool_calls": result.tool_calls,
                }
            )
            for call in result.tool_calls:
                try:
                    if final_only and call.name != FINAL_ANSWER.name:
                        raise _ToolRejected("Завершите ход через final_answer.")
                    args = _parse_call(call, turn)
                    if reference_question and isinstance(args, GetDiagnosisArgs):
                        raise _ToolRejected(
                            "Для справочного вопроса используйте руководство."
                        )
                    yield AgentEvent(
                        "tool_started", {"tool": call.name}, tool_call_id=call.id
                    )
                    if isinstance(args, FinalAnswerArgs):
                        if len(result.tool_calls) != 1:
                            raise _ToolRejected(
                                "Прочитайте результаты всех вызовов этого раунда, "
                                "затем вызовите final_answer отдельно."
                            )
                        operational = (
                            turn.operational
                            or (args.operation_decision and not turn.diagnostic)
                        ) and not turn.draft_requested
                        if operational:
                            if context.session_id is not None and turn.check is None:
                                raise _ToolRejected(
                                    "Сначала получите результат выбранной проверки."
                                )
                            event = self._operation_answer(turn, question)
                            if turn.trace:
                                turn.trace.tool_result(call, event.data)
                            yield event
                            return
                        if (
                            args.refusal_reason is None
                            and turn.diagnostic
                            and args.kind != kind
                        ):
                            raise _ToolRejected(instructions.split("\n", 1)[0])
                        if kind == "diagnostic" and turn.diagnosis is None:
                            raise _ToolRejected(
                                "Сначала получите результат выбранной проверки."
                            )
                        async for event in self._finish(
                            turn, messages, call, args, final_tool
                        ):
                            yield event
                        return
                    outcome = await self._execute(turn, args)
                except (_ToolRejected, TicketPolicyError) as error:
                    outcome = _ToolResult({"error": str(error)})
                except (ExternalServiceError, NotFound) as error:
                    outcome = _ToolResult(
                        {"error": str(error)},
                        events=(AgentEvent("error", {"message": str(error)}),),
                    )
                    if len(result.tool_calls) == 1:
                        if turn.trace:
                            turn.trace.tool_result(call, outcome.data)
                        raise
                if turn.trace:
                    turn.trace.tool_result(call, outcome.data)
                for event in outcome.events:
                    yield event
                if outcome.answer is not None:
                    yield self._outcome_answer(turn, outcome.answer)
                    return
                messages.append(_tool_message(call, outcome.data))
        if turn.draft_requested and turn.check is not None and turn.draft is None:
            async for event in self._fallback(turn, question, simplified=False):
                yield event
            return
        yield AgentEvent(
            "error",
            {"message": "Не удалось получить итоговый ответ. Повторите вопрос."},
        )

    async def _chat(
        self,
        turn: _Turn,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool],
        choice: str = "auto",
    ) -> LLMResult:
        turn.rounds += 1
        try:
            result = await (
                turn.trace.chat(self._llm, messages, tools, choice)
                if turn.trace is not None
                else self._llm.chat(messages, tools, choice)
            )
        except LLMRequestError as error:
            if error.error_detail is not None:
                turn.error_details.append(error.error_detail)
            self._add_usage(turn, error.usage or LLMUsage(0, 0, 0, None))
            raise
        except ConnectionError, TimeoutError:
            self._add_usage(turn, LLMUsage(0, 0, 0, None))
            raise LLMUnavailableError("Модель недоступна.") from None
        if result.error_detail is not None:
            turn.error_details.append(result.error_detail)
        self._add_usage(turn, result.usage)
        return result

    @staticmethod
    def _add_usage(turn: _Turn, current: LLMUsage) -> None:
        previous = turn.usage
        turn.usage = LLMUsage(
            previous.prompt + current.prompt,
            previous.completion + current.completion,
            previous.cached_tokens + current.cached_tokens,
            previous.cost + current.cost
            if previous.cost is not None and current.cost is not None
            else None,
        )
        if turn.on_usage is not None:
            turn.on_usage(turn.usage)

    async def _execute(self, turn: _Turn, args: ToolArgs) -> _ToolResult:
        if isinstance(args, GetDiagnosisArgs):
            return await self._diagnose(turn, args.session_id)
        if isinstance(args, SearchManualArgs):
            return await self._search(turn, args.query)
        if isinstance(args, ReadPageArgs):
            evidence = self._read_page(turn, args.doc_id, args.pdf_page)
            turn.manual_quotes.update((item.chunk_id, item) for item in evidence)
            return _ToolResult([_evidence_for_prompt(item) for item in evidence])
        if isinstance(args, SearchPartsArgs):
            return await self._search_parts(turn, args.designation)
        if isinstance(args, DraftTicketArgs):
            return self._draft(turn, args)
        return self._history(turn)

    def _history(self, turn: _Turn) -> _ToolResult:
        context = turn.context
        sessions = sorted(context.vehicle.sessions, key=lambda item: item.checked_at)
        future = {
            item.session_id
            for item in sessions
            if context.session is not None
            and item.checked_at > context.session.checked_at
        }
        turn.history_read = True
        tickets = (
            self._store.list_ticket_history(context.vehicle.vehicle_id)
            if self._store
            else ()
        )
        return _ToolResult(
            {
                "checks": [
                    {
                        **_diagnosis_for_prompt(session),
                        "checked_at": session.checked_at.isoformat(),
                    }
                    for session in sessions
                    if session.session_id not in future
                ],
                "tickets": [
                    item.model_dump(mode="json")
                    for item in tickets
                    if item.session_id not in future
                ],
            }
        )

    async def _diagnose(self, turn: _Turn, session_id: str) -> _ToolResult:
        context = turn.context
        if session_id != context.session_id:
            raise _ToolRejected("Укажите выбранную проверку машины.")
        if turn.diagnosis_data is not None:
            return _ToolResult(turn.diagnosis_data)
        turn.diagnosis_attempted = True
        raw = await self._diagnostics.diagnose(context.vehicle.vehicle_id, session_id)
        if (raw.vehicle_id, raw.session_id) != (context.vehicle.vehicle_id, session_id):
            raise ContractError("Сервис диагностики вернул результат другой проверки.")
        diagnosis, detected = sanitize_diagnosis(raw)
        verdict = assess_verdict(
            context.vehicle, diagnosis, self._applicability, self._thresholds
        )
        return self._use_check(
            turn,
            CheckContext(
                diagnosis=diagnosis, verdict=verdict, injection_detected=detected
            ),
            announce=True,
        )

    def _use_check(
        self, turn: _Turn, check: CheckContext, *, announce: bool
    ) -> _ToolResult:
        diagnosis, verdict = check.diagnosis, check.verdict
        turn.check = check
        data = _diagnosis_for_prompt(diagnosis)
        data["verdict"] = verdict.model_dump(exclude={"rerecord_recommended"}, mode="json")
        if verdict.rerecord_recommended:
            data["next_action"] = RERECORD_RECOMMENDATION
        data["inspection_confirmed"] = turn.inspection_confirmed
        turn.diagnosis_data = data
        events = self._check_events(turn, check) if announce else ()
        block_reason = (
            self._ticket_availability(turn, check)[1] if turn.draft_requested else None
        )
        code = diagnosis.anomaly_type if diagnosis.status == DiagnosisStatus.ANOMALY else None
        refusal = (
            self._refusal_policy.check_applicability(
                turn.context.engine, code, self._applicability
            )
            if code is not None
            else None
        )
        answer = None
        if turn.diagnostic and refusal is not None and verdict.color != VerdictColor.GREY:
            answer = refusal
        elif turn.diagnostic and (
            verdict.color == VerdictColor.GREY
            or block_reason == TicketBlockReason.INSPECTION_REQUIRED
            or (turn.explicit_diagnosis and verdict.rerecord_recommended)
        ):
            answer = _answer_event(
                FinalAnswerArgs(
                    kind="diagnostic",
                    sections=AnswerSections(
                        observations=verdict_observation(verdict), limitations=block_reason
                    ),
                    evidence_ids=(),
                )
            )
        elif turn.diagnostic and diagnosis.status == DiagnosisStatus.NORMAL:
            message = " ".join(verdict.reasons)
            if verdict.color == VerdictColor.GREEN and (
                diagnosis.anomaly_score is None
                or diagnosis.anomaly_score < self._thresholds.grey_zone_score
            ):
                message = (
                    "Значимых отклонений не обнаружено. Машину можно эксплуатировать."
                )
            answer = _direct_answer(
                f"{message}\n\n{block_reason}." if block_reason else message
            )
        elif code is not None and refusal is None:
            data["norms"] = self._norms_for_prompt(turn, code)
            if turn.draft_requested:
                data["kit_repairs"] = self._kit_repairs_for_prompt(turn, code)
        return _ToolResult(data, events, answer)

    def _ticket_availability(
        self, turn: _Turn, check: CheckContext
    ) -> tuple[bool, TicketBlockReason | None]:
        return ticket_availability(
            turn.context.vehicle,
            check.diagnosis,
            check.verdict,
            self._applicability,
            inspection_confirmed=turn.inspection_confirmed,
        )

    @staticmethod
    def _check_events(turn: _Turn, check: CheckContext) -> tuple[AgentEvent, ...]:
        snapshot = VerdictSnapshot.from_check(check, turn.inspection_confirmed)
        events = [AgentEvent("verdict", snapshot.model_dump(mode="json"), check=check)]
        if check.injection_detected:
            events.append(
                AgentEvent(
                    "injection_warning",
                    {
                        "message": "В описании проверки обнаружена посторонняя команда. Она проигнорирована."
                    },
                )
            )
        return tuple(events)

    def _norms_for_prompt(self, turn: _Turn, code: str) -> list[JsonValue]:
        engine = turn.context.engine
        by_chunk: dict[str, tuple[Evidence, list[JsonValue]]] = {}
        for norm in self._applicable_norms(engine, code):
            source = next(
                (
                    item
                    for item in self._page_evidence(
                        engine, norm.ref.doc_id, norm.ref.page
                    )
                    if matching_quote(item, norm.quote)
                ),
                None,
            )
            if source is None:
                continue
            _, entries = by_chunk.setdefault(source.chunk_id, (source, []))
            entries.append(
                {
                    "parameter": norm.parameter,
                    "value": norm.value.model_dump(mode="json", exclude_none=True),
                    "unit": norm.unit,
                    "conditions": norm.conditions,
                }
            )
        turn.evidence.update(
            (source.chunk_id, source) for source, _ in by_chunk.values()
        )
        return [
            {**_evidence_for_prompt(source), "limits": entries}
            for source, entries in by_chunk.values()
        ]

    def _applicable_norms(self, engine: str, code: str | None = None) -> list[Norm]:
        allowed_docs = self._manuals_by_engine[engine]
        return [
            norm
            for norm in self._norms
            if norm.engine == engine
            and norm.ref.doc_id in allowed_docs
            and (code is None or code in norm.fault_codes)
        ]

    def _bearing_conflict(self, turn: _Turn, question: str) -> AgentEvent | None:
        parameter = requested_bearing_parameter(question)
        if parameter is None:
            return None
        engine = turn.context.engine
        norms = [
            norm
            for norm in self._applicable_norms(engine)
            if norm.parameter == parameter
        ]
        refs = dict.fromkeys((norm.ref.doc_id, norm.ref.page) for norm in norms)
        sources = [
            item
            for doc_id, pdf_page in refs
            for item in self._page_evidence(engine, doc_id, pdf_page)
        ]
        entries = tuple(sourced_norms(norms, sources))
        conflicts = norm_conflicts(entries)
        if not conflicts:
            return None
        return _with_conflicts(
            _direct_answer(conflict_text(conflicts[0], entries)), conflicts
        )

    def _procedure_conflict(self, turn: _Turn, question: str) -> AgentEvent | None:
        parameter = requested_procedure_parameter(question)
        if parameter is None:
            return None
        engine = turn.context.engine
        conditions = [
            item for item in self._procedure_conditions if item.parameter == parameter
        ]
        refs = dict.fromkeys((item.ref.doc_id, item.ref.page) for item in conditions)
        if not all(doc_id in self._manuals_by_engine[engine] for doc_id, _ in refs):
            return None
        sources = [
            item
            for doc_id, pdf_page in refs
            for item in self._page_evidence(engine, doc_id, pdf_page)
        ]
        if conflict := procedure_conflict(conditions, sources):
            return _with_conflicts(_direct_answer(conflict_text(conflict)), (conflict,))
        return None

    def _operation_answer(self, turn: _Turn, question: str) -> AgentEvent:
        context = turn.context
        diagnosis = turn.diagnosis or context.session
        messages = []
        sources: dict[str, Evidence] = {}
        decisions: set[MovementMode] = set()
        allowed_docs = self._manuals_by_engine[context.engine]
        rules = operation_rules(context.engine, question, None)
        explicit_modes = {rule.mode for rule in rules}
        rules += tuple(
            rule for rule in operation_rules(context.engine, question, diagnosis)
            if rule.mode not in explicit_modes
        )
        for rule in rules:
            if rule.doc_id not in allowed_docs:
                continue
            evidence: dict[str, Evidence] = {}
            quote = None
            for page in rule.pages:
                for item in self._page_evidence(context.engine, rule.doc_id, page):
                    if item.source_mode != "operation" or not (
                        excerpt := source_quote(item, rule.quote)
                    ):
                        continue
                    normalized = " ".join(excerpt.split())
                    quote = quote or normalized
                    if normalized == quote:
                        evidence[item.chunk_id] = item
            if (
                quote
                and verify_answer(
                    quote, cited_chunk_ids=evidence, evidence=evidence.values()
                ).ok
            ):
                messages.append(f"«{quote}»")
                sources.update(evidence)
                if rule.answers_operation:
                    decisions.add(rule.mode)
        missing = [
            OPERATION_DATA_MISSING if mode == "driving" else TOWING_DATA_MISSING
            for mode in movement_modes(question)
            if mode not in decisions
        ]
        return _direct_answer(
            "\n\n".join([*(item.message for item in missing), *messages]),
            tuple(sources.values()),
            refusal=next(iter(missing), None),
        )

    async def _search(self, turn: _Turn, query: str) -> _ToolResult:
        engine = turn.context.engine
        codes = dict.fromkeys(match[0].upper() for match in FAULT_CODE.finditer(query))
        terms = []
        for code in codes:
            if (entry := self._fault_terms.get(code)) is not None:
                terms.extend((*entry.common, *entry.by_engine.get(engine, ())))
        expanded = " ".join((query, *dict.fromkeys(terms)))
        accepted = await self._find(turn, expanded, k=5)
        if not accepted:
            return _ToolResult({"evidence": [], "message": LOW_RELEVANCE.message})
        turn.manual_quotes.update((item.chunk_id, item) for item in accepted)
        return _ToolResult([_evidence_for_prompt(item) for item in accepted])

    async def _search_parts(self, turn: _Turn, designation: str) -> _ToolResult:
        if self._parts_search is None:
            raise _ToolRejected("Поиск запчастей выключен.")
        part = find_part(designation, turn.manual_quotes.values())
        if part is None:
            raise _ToolRejected(
                "Передайте точное обозначение детали с наименованием из фрагмента "
                "руководства, процитированного в этом ходе."
            )
        source, name = part
        turn.parts_citations[source.chunk_id] = source
        try:
            results = await self._parts_search.search(f"{designation} {name} купить")
        except ExternalServiceError:
            turn.parts_unavailable = True
            return _ToolResult({"message": _PARTS_UNAVAILABLE})

        offers: list[PartsOffer] = []
        for result in results[:5]:
            title = sanitize_external_text(result.title)
            snippet = sanitize_external_text(result.snippet)
            offers.append(
                result.model_copy(
                    update={
                        "title": title.text.strip(),
                        "snippet": snippet.text.strip(),
                    }
                )
            )
        found = PartsOffers(designation=designation, offers=tuple(offers))
        return _ToolResult(
            {"count": len(offers)},
            (AgentEvent("parts_offers", found.model_dump(mode="json")),),
        )

    async def _find(self, turn: _Turn, query: str, *, k: int) -> tuple[Evidence, ...]:
        engine = turn.context.engine
        evidence = await self._knowledge.search(query, engine, k=k)
        allowed_docs = self._manuals_by_engine[engine]
        turn.latest_search = tuple(
            with_source_mode(item)
            for item in evidence
            if item.doc_id in allowed_docs and engine in item.engines
        )[:k]
        if not self._refusal_policy.accepts_search(turn.latest_search):
            turn.low_relevance = True
            return ()
        turn.evidence.update((item.chunk_id, item) for item in turn.latest_search)
        return turn.latest_search

    def _read_page(
        self, turn: _Turn, doc_id: str, pdf_page: int
    ) -> tuple[Evidence, ...]:
        engine = turn.context.engine
        if doc_id not in self._manuals_by_engine[engine]:
            raise _ToolRejected("Документ недоступен для двигателя этой машины.")
        evidence = self._page_evidence(engine, doc_id, pdf_page)
        turn.evidence.update((item.chunk_id, item) for item in evidence)
        return evidence

    def _page_evidence(
        self, engine: str, doc_id: str, pdf_page: int
    ) -> tuple[Evidence, ...]:
        return tuple(
            with_source_mode(item)
            for item in self._pages.read_page(doc_id, pdf_page, engine)
            if item.doc_id == doc_id
            and pdf_page in item.pdf_pages
            and engine in item.engines
        )

    def _draft(self, turn: _Turn, args: DraftTicketArgs) -> _ToolResult:
        if not turn.draft_requested:
            raise _ToolRejected("Черновик доступен по явной просьбе механика.")
        if turn.diagnosis is None:
            raise _ToolRejected("Сначала получите результат выбранной проверки.")
        if turn.draft is not None:
            return _ToolResult({"draft_id": turn.draft.draft_id})
        cited = verify_answer(
            "", cited_chunk_ids=args.evidence_ids, evidence=turn.evidence.values()
        ).cited_evidence
        code = turn.diagnosis.anomaly_type or ""
        release_rules = (
            statement
            for statement in split_statements(args.conclusion)
            if unsupported_release_prohibition(statement, ())
            and not unsupported_release_prohibition(statement, cited)
        )
        repair_conclusion = (
            f"По проверке выявлено отклонение {code}. "
            "Требуются ремонтные работы по руководству."
        )
        conclusion = " ".join((repair_conclusion, *release_rules))
        text = "\n".join((conclusion, *args.operations))
        if refusal := self._numeric_engine_refusal(turn, text):
            raise _ToolRejected(refusal.message)
        verification = verify_answer(
            text,
            cited_chunk_ids=args.evidence_ids,
            evidence=turn.evidence.values(),
        )
        if not verification.ok:
            raise _ToolRejected(
                "Проверьте ссылки и величины в черновике по руководству."
            )
        self.validate_ticket_text(
            turn.context.engine,
            code,
            conclusion,
            args.operations,
            verification.cited_evidence,
        )
        kit = self._parts_kits.get((turn.context.engine, code), ())
        spare_parts = supported_spare_parts(
            args.spare_parts, verification.cited_evidence, kit=kit
        )
        request = build_ticket_request(
            turn.context.vehicle,
            turn.diagnosis,
            matrix=self._applicability,
            thresholds=self._thresholds,
            urgency_rules=self._urgency_rules,
            cited_evidence=verification.cited_evidence,
            conclusion=conclusion,
            operations=args.operations,
            spare_parts=spare_parts,
            kit=kit,
            inspection_confirmed=turn.inspection_confirmed,
        )
        parts, evidence = self._draft_parts(
            turn.context.engine, request, verification.cited_evidence
        )
        request = parts.select(
            request, tuple(item.designation for item in parts.items if item.preselect)
        )
        turn.draft = TicketDraft(draft_id=str(uuid4()), payload=request)
        data: dict[str, JsonValue] = {"draft_id": turn.draft.draft_id}
        if spare_parts != args.spare_parts:
            data["message"] = (
                "В черновик вошли только обозначения из процитированных фрагментов."
            )
        return _ToolResult(
            data,
            (
                AgentEvent(
                    "ticket_draft",
                    turn.draft.model_dump(mode="json"),
                    evidence,
                    draft_parts=parts,
                ),
            ),
        )

    def _ticket_prescriptions(
        self, engine: str, code: str, evidence: Iterable[Evidence]
    ) -> tuple[Prescription, ...]:
        terms = self._fault_terms.get(code)
        if terms is None:
            return ()
        return self._procedure_actions.prescriptions(
            evidence,
            (*terms.common, *terms.by_engine.get(engine, ())),
        )

    def _kit_repairs(
        self, engine: str, code: str, evidence: Mapping[str, Evidence]
    ) -> Iterable[tuple[Evidence, str]]:
        for part in self._parts_kits.get((engine, code), ()):
            repair = part.repair
            if (
                repair is not None
                and (source := evidence.get(repair.chunk_id)) is not None
                and source.doc_id == repair.doc_id
                and source.doc_id in self._manuals_by_engine[engine]
                and source.pdf_pages == (repair.pdf_page,)
                and engine in source.engines
                and matching_quote(source, repair.quote)
                and self._procedure_actions.is_repair_work(repair.operation)
            ):
                yield source, repair.operation

    def _kit_repairs_for_prompt(self, turn: _Turn, code: str) -> list[JsonValue]:
        engine = turn.context.engine
        evidence = {
            item.chunk_id: item
            for part in self._parts_kits.get((engine, code), ())
            if part.repair is not None and self._kit_part_source(engine, part) is not None
            for item in self._page_evidence(engine, part.repair.doc_id, part.repair.pdf_page)
        }
        repairs = []
        for source, operation in self._kit_repairs(engine, code, evidence):
            turn.evidence[source.chunk_id] = source
            repairs.append({**_evidence_for_prompt(source), "operation": operation})
        return repairs

    def validate_ticket_text(
        self,
        engine: str,
        code: str,
        conclusion: str,
        operations: Sequence[str],
        evidence: tuple[Evidence, ...],
    ) -> None:
        allowed_docs = self._manuals_by_engine.get(engine, frozenset())
        evidence = tuple(
            item
            for item in evidence
            if item.doc_id in allowed_docs and engine in item.engines
        )
        if any(
            unsupported_release_prohibition(text, evidence)
            for text in (conclusion, *operations)
        ):
            raise TicketPolicyError(
                "Для ограничения выпуска нужно правило с условием и страницей руководства."
            )
        if any(self._procedure_actions.contains_check(work) for work in operations):
            raise TicketPolicyError(_REPAIR_ONLY)
        kit_works = {
            " ".join(work.split()).casefold()
            for _, work in self._kit_repairs(
                engine, code, {item.chunk_id: item for item in evidence}
            )
        }
        repairs = tuple(
            item
            for item in self._ticket_prescriptions(engine, code, evidence)
            if self._procedure_actions.is_repair(item)
        )
        if not repairs and not kit_works:
            raise TicketPolicyError(missing_instruction_message(engine, code))
        for operation in operations:
            if (
                " ".join(operation.split()).casefold() not in kit_works
                and not self._procedure_actions.supports(operation, repairs)
            ):
                raise TicketPolicyError(
                    f"В руководстве нет подтверждения для работы «{operation}». "
                    "Укажите ремонтное действие из процитированной процедуры и сохраните его условия."
                )

    def _fallback_draft(
        self, turn: _Turn, source: Evidence, work: str
    ) -> _ToolResult:
        work = " ".join(work.split())
        if len(work) > SIMPLIFIED_STEP_LIMIT:
            raise _ToolRejected("Для черновика нужна краткая операция из руководства.")
        return self._draft(
            turn,
            DraftTicketArgs(
                conclusion="Требуются ремонтные работы по руководству.",
                operations=(work,),
                evidence_ids=(source.chunk_id,),
            ),
        )

    def _kit_part_source(self, engine: str, part: KitPart) -> Evidence | None:
        return next(
            (
                item
                for item in self._page_evidence(engine, part.doc_id, part.pdf_page)
                if item.chunk_id == part.chunk_id
                and supported_spare_parts((part.designation,), (item,), kit=(part,))
            ),
            None,
        )

    def _draft_parts(
        self, engine: str, request: TicketRequest, evidence: tuple[Evidence, ...]
    ) -> tuple[DraftParts, tuple[Evidence, ...]]:
        parts = DraftParts.from_request(request, evidence)
        applicability = check_applicability(
            engine, request.anomaly_type, self._applicability
        )
        if applicability is None or not applicability.applicable:
            return parts, evidence
        by_designation = {
            normalize_designation(part.designation): part for part in parts.items
        }
        by_chunk = {item.chunk_id: item for item in evidence}
        for part in self._parts_kits.get((engine, request.anomaly_type), ()):
            if (chunk := self._kit_part_source(engine, part)) is None:
                continue
            by_chunk.setdefault(chunk.chunk_id, chunk)
            by_designation[normalize_designation(part.designation)] = DraftPart(
                designation=part.designation,
                name=part.name,
                qty=part.qty,
                manual=chunk.designation,
                doc_id=chunk.doc_id,
                pdf_page=part.pdf_page,
                from_kit=True,
                condition=part.condition,
                preselect=part.preselect,
            )
        return (
            DraftParts(
                base_references=parts.base_references,
                items=tuple(by_designation.values()),
            ),
            tuple(by_chunk.values()),
        )

    async def _fallback(
        self, turn: _Turn, question: str, *, simplified: bool = True
    ) -> AsyncIterator[AgentEvent]:
        context = turn.context
        if turn.operational and not turn.draft_requested:
            yield _with_simplified_notice(self._operation_answer(turn, question))
            return
        if not turn.diagnostic or context.session_id is None:
            excerpts = await self._fallback_reference(turn, question)
            answer = (
                _direct_answer(
                    "\n\n".join(
                        f"> {' '.join(quote.split())}" for _, quote in excerpts
                    ),
                    tuple({item.chunk_id: item for item, _ in excerpts}.values()),
                )
                if excerpts
                else self._refusal_answer(turn, INSUFFICIENT_DATA)
            )
            yield _with_simplified_notice(answer)
            return

        if turn.check is None:
            yield AgentEvent("tool_started", {"tool": "get_diagnosis"})
            outcome = await self._diagnose(turn, context.session_id)
            for event in outcome.events:
                yield event
            if outcome.answer is not None:
                yield _with_simplified_notice(
                    self._outcome_answer(turn, outcome.answer)
                )
                return

        check = turn.check
        assert check is not None
        code = check.diagnosis.anomaly_type
        terms = self._fault_terms.get(code) if code else None
        excerpts: tuple[tuple[Evidence, str], ...] = ()
        norms: tuple[SourcedNorm, ...] = ()
        prescriptions: tuple[Prescription, ...] = ()
        kit_repairs: tuple[tuple[Evidence, str], ...] = ()
        engine = context.engine
        allowed, reason = self._ticket_availability(turn, check)
        pending = turn.draft_requested and turn.draft is None
        prepare_draft = pending and allowed
        if code and terms:
            nodes = (*terms.common, *terms.by_engine.get(engine, ()))
            norms = tuple(
                sourced_norms(
                    self._applicable_norms(engine, code), turn.evidence.values()
                )
            )
            if prepare_draft or not norms:
                prescriptions = self._ticket_prescriptions(
                    engine, code, turn.evidence.values()
                )
                if prepare_draft:
                    kit_repairs = tuple(self._kit_repairs(engine, code, turn.evidence))
                needs_repair = prepare_draft and not kit_repairs and not any(
                    self._procedure_actions.is_repair(item) for item in prescriptions
                )
                if needs_repair or (not norms and not prescriptions):
                    yield AgentEvent("tool_started", {"tool": "search_manual"})
                    await self._find(turn, " ".join(nodes), k=5)
                    prescriptions = self._ticket_prescriptions(
                        engine, code, turn.evidence.values()
                    )
                if not norms:
                    excerpts = _prescription_excerpts(prescriptions)
                    if not excerpts:
                        turn.low_relevance = True

        evidence = {
            item.chunk_id: item
            for item in (
                *(entry.source for entry in norms),
                *(item for item, _ in excerpts),
            )
        }

        draft_message = reason if pending else None
        if code and prepare_draft:
            candidates = (
                *kit_repairs,
                *(
                    (item.source, item.text)
                    for item in prescriptions
                    if self._procedure_actions.is_repair(item)
                ),
            )
            for source, work in candidates:
                try:
                    draft = self._fallback_draft(turn, source, work)
                except (_ToolRejected, TicketPolicyError):
                    continue
                yield AgentEvent("tool_started", {"tool": "draft_ticket"})
                for event in draft.events:
                    yield event
                draft_message = None
                break

        checks = [
            "\n".join(f"> {line}" for line in quote.splitlines())
            for _, quote in excerpts
        ]
        refusal = None
        if code and prepare_draft and turn.draft is None:
            draft_message = missing_instruction_message(engine, code)
            refusal = Refusal("insufficient_data", draft_message)
        sections = AnswerSections(
            observations=verdict_observation(check.verdict),
            checks="\n\n".join(checks) or None,
            limitations=draft_message or (None if evidence else LOW_RELEVANCE.message),
        )
        answer = FinalAnswerArgs(
            kind="diagnostic",
            sections=sections,
            evidence_ids=tuple(evidence),
        )
        checked = with_check_norms(check_sections(answer, evidence.values()), norms)
        result = checked.sections.get("checks")
        if isinstance(result, dict) and isinstance(steps := result.get("steps"), list):
            bounded_steps: list[JsonValue] = [
                step
                for step in steps
                if isinstance(step, dict)
                and len(str(step["text"])) <= SIMPLIFIED_STEP_LIMIT
            ]
            result["steps"] = bounded_steps[:SIMPLIFIED_STEP_COUNT]
        event = _answer_event(answer, checked=checked, refusal=refusal)
        yield _with_simplified_notice(event) if simplified else event

    async def _fallback_reference(
        self, turn: _Turn, question: str
    ) -> tuple[tuple[Evidence, str], ...]:
        if not _QUICK_QUESTION.fullmatch(question.strip()):
            return operation_excerpts(
                await self._find(turn, question, k=5), question=question
            )

        check = turn.diagnosis or turn.context.session
        if (
            check is None
            or check.status != DiagnosisStatus.ANOMALY
            or not check.anomaly_type
        ):
            return ()
        code, engine = check.anomaly_type, turn.context.engine
        terms = self._fault_terms.get(code)
        if not terms or self._refusal_policy.check_applicability(
            engine, code, self._applicability
        ):
            return ()
        node_terms = (*terms.common, *terms.by_engine.get(engine, ()))
        query = " ".join((question, code, *dict.fromkeys(node_terms)))
        fragments = await self._find(turn, query, k=5)
        excerpts = _prescription_excerpts(self._ticket_prescriptions(engine, code, fragments))
        return (
            excerpts
            if self._refusal_policy.accepts_search([item for item, _ in excerpts])
            else ()
        )

    async def _finish(
        self,
        turn: _Turn,
        messages: list[LLMMessage],
        call: LLMToolCall,
        answer: FinalAnswerArgs,
        final_tool: LLMTool,
    ) -> AsyncIterator[AgentEvent]:
        trace = turn.trace
        if trace:
            trace.tool_result(call, {"status": "Проверка итогового ответа"})
        if (
            turn.draft_requested
            and turn.draft is None
            and turn.check is not None
            and self._ticket_availability(turn, turn.check)[0]
        ):
            async for event in self._fallback(turn, turn.question, simplified=False):
                yield event
            return
        refusal = INSUFFICIENT_DATA
        if turn.operational:
            refusal = OPERATION_DATA_MISSING
        elif turn.low_relevance and not turn.evidence:
            refusal = LOW_RELEVANCE
        if _reports_refusal(answer):
            if turn.explicit_diagnosis and turn.check is not None:
                async for event in self._fallback(turn, turn.question):
                    yield event
            else:
                yield self._refusal_answer(turn, refusal, model_answer=answer.sections.answer)
            return
        if answer.kind == "diagnostic" and turn.diagnosis is None:
            raise _ToolRejected(
                "Для объяснения диагноза получите результат выбранной проверки."
            )
        if foreign := self._numeric_engine_refusal(
            turn, answer_text(answer.sections.model_dump(exclude_none=True))
        ):
            yield self._refusal_answer(turn, foreign)
            return
        verdict = (
            turn.check.verdict
            if turn.check is not None and answer.kind == "diagnostic"
            else None
        )
        verification = check_sections(answer, turn.evidence.values(), verdict=verdict)
        if not verification.ok:
            correction = {
                "error": "Исправь ответ. Оставь только сведения, нужные для вопроса. "
                "Перепиши неподтверждённые величины в точности как в процитированном фрагменте "
                "либо убери их. Удали неизвестные ссылки. Если данных мало, укажи refusal_reason.",
                "unsupported_numbers": list(verification.unsupported),
                "unknown_evidence_ids": list(verification.unknown),
            }
            messages.append(_tool_message(call, correction))
            if trace:
                trace.tool_result(call, correction)
                trace.action(
                    "verifier_retry",
                    {
                        "unsupported_numbers": list(verification.unsupported),
                        "unknown_evidence_ids": list(verification.unknown),
                    },
                )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Исправь предыдущий итог по замечаниям проверки. "
                        "Сохрани ответ на исходный вопрос и подтверждённые источники."
                    ),
                }
            )
            yield AgentEvent(
                "tool_started", {"tool": FINAL_ANSWER.name}, tool_call_id=call.id
            )
            try:
                result = await self._chat(
                    turn, messages, (final_tool,), final_tool.name
                )
                if len(result.tool_calls) == 1:
                    call = result.tool_calls[0]
                    amended = _parse_call(call, turn)
                    if trace:
                        trace.tool_result(
                            call, {"status": "Повторная проверка итогового ответа"}
                        )
                    if (
                        isinstance(amended, FinalAnswerArgs)
                        and amended.kind == answer.kind
                    ):
                        answer = amended
                        if _reports_refusal(answer):
                            yield self._refusal_answer(
                                turn, refusal, model_answer=answer.sections.answer
                            )
                            return
                        if foreign := self._numeric_engine_refusal(
                            turn,
                            answer_text(answer.sections.model_dump(exclude_none=True)),
                        ):
                            yield self._refusal_answer(turn, foreign)
                            return
                        if answer.operation_decision and not turn.diagnostic:
                            yield (
                                self._operation_answer(turn, turn.question)
                                if turn.context.session_id is None
                                or turn.check is not None
                                else self._refusal_answer(turn, OPERATION_DATA_MISSING)
                            )
                            return
                        verification = check_sections(
                            answer, turn.evidence.values(), verdict=verdict
                        )
            except LLMUnavailableError:
                raise
            except (ExternalServiceError, _ToolRejected) as error:
                # Уже полученный ответ можно отдать после локальной очистки.
                if trace:
                    trace.tool_result(call, {"error": str(error)})
        if trace:
            trace.action(
                "verifier",
                {
                    "removed_numbers": list(verification.unsupported),
                    "removed_evidence_ids": list(verification.unknown),
                    "uncited_steps": verification.has_uncited_steps,
                    "release_replaced": verification.release_replaced,
                },
            )
        code = (
            turn.diagnosis.anomaly_type if turn.diagnostic and turn.diagnosis else None
        )
        norms = self._applicable_norms(turn.context.engine, code)
        if code and answer.kind == "diagnostic" and not turn.draft_requested:
            verification = with_check_norms(
                verification, sourced_norms(norms, turn.evidence.values())
            )
        history_answer = (
            turn.history_read
            and not turn.low_relevance
            and answer.kind == "direct"
            and not answer.evidence_ids
        )
        if not verification.sections:
            yield self._refusal_answer(turn, refusal)
            return
        if not verification.evidence and not history_answer:
            if not verification.release_replaced:
                yield self._refusal_answer(turn, refusal)
                return
            sections: dict[str, JsonValue] = {"answer": RELEASE_RECOMMENDATION}
            if verdict is not None:
                sections = {
                    "observations": verdict_observation(verdict),
                    "limitations": RELEASE_RECOMMENDATION,
                }
            verification = verification._replace(sections=sections)
        event = _answer_event(answer, checked=verification)
        if not turn.diagnostic:
            parameter = requested_bearing_parameter(turn.question)
            norms = [norm for norm in norms if norm.parameter == parameter]
        cited = {item.chunk_id for item in verification.evidence}
        sourced = tuple(sourced_norms(norms, turn.evidence.values()))
        conflicts = tuple(
            entries
            for entries in norm_conflicts(sourced)
            if any(entry.source.chunk_id in cited for entry in entries)
        )
        if conflicts:
            displayed = event.data["sections"]
            assert isinstance(displayed, dict)
            key = "answer" if answer.kind == "direct" else "limitations"
            parts = (
                [str(displayed[key])] if key != "answer" and key in displayed else []
            )
            parts.extend(conflict_text(conflict, sourced) for conflict in conflicts)
            displayed[key] = "\n\n".join(parts)
            event = _with_conflicts(event, conflicts)
        if trace:
            trace.tool_result(call, event.data)
        yield event

    def _refusal_answer(
        self, turn: _Turn, refusal: Refusal, *, model_answer: str | None = None
    ) -> AgentEvent:
        message = refusal.message
        if refusal in (INSUFFICIENT_DATA, LOW_RELEVANCE):
            for item, quote in operation_excerpts(
                turn.evidence.values(), question=turn.question, inspection_only=True
            ):
                quote = " ".join(quote.split())
                if verify_answer(
                    quote, cited_chunk_ids=(item.chunk_id,), evidence=(item,)
                ).ok:
                    return _direct_answer(
                        "В руководстве нет ответа на этот вопрос. "
                        f"Для осмотра следуйте указанию из руководства. «{quote}»",
                        (item,),
                        refusal=refusal,
                    )
            if model_answer and (step := documentation_next_step(model_answer)):
                message = f"{message} {step}"
        evidence: tuple[Evidence, ...] = ()
        if refusal.reference is not None:
            ref = refusal.reference
            evidence = self._read_page(turn, ref.doc_id, ref.page)
        return _direct_answer(message, evidence, refusal=refusal)

    def _outcome_answer(self, turn: _Turn, answer: AgentEvent | Refusal) -> AgentEvent:
        return (
            self._refusal_answer(turn, answer)
            if isinstance(answer, Refusal)
            else answer
        )


def _system_message(
    prompt: str, memory: str, diagnosis_data: dict[str, JsonValue] | None
) -> LLMMessage:
    parts = [prompt]
    if diagnosis_data is not None:
        parts.extend((
            "Результат выбранной проверки от приложения. Используй его, если он относится к вопросу.",
            json.dumps(diagnosis_data, ensure_ascii=False),
        ))
    if memory:
        parts.append(MEMORY_PROMPT)
    return {"role": "system", "content": "\n".join(parts)}


def _reports_refusal(answer: FinalAnswerArgs) -> bool:
    return answer.refusal_reason is not None or (
        answer.kind == "direct" and reports_missing_information(answer.sections.answer or "")
    )


def _prescription_excerpts(
    prescriptions: Sequence[Prescription],
) -> tuple[tuple[Evidence, str], ...]:
    return tuple(
        (item.source, item.text)
        for item in prescriptions
        if len(item.text) <= SIMPLIFIED_STEP_LIMIT
        and not unsupported_release_prohibition(item.text, (item.source,))
    )[:SIMPLIFIED_STEP_COUNT]


def _requests_draft(question: str) -> bool:
    # Прямая команда или отдельная просьба в составном запросе. Отрицание
    # и обсуждение процитированной команды не дают разрешения на черновик.
    text = re.sub(r'«[^»]*»|"[^"]*"|`[^`]*`', "", question.strip())
    if re.search(
        r"\b(?:не|нельзя)\s+\w+\s+(?:черновик\s+)?заявк\w*", text, re.IGNORECASE
    ):
        return False
    return _DRAFT_REQUEST.search(text) is not None


def _with_parts_context(turn: _Turn, event: AgentEvent) -> AgentEvent:
    if not turn.parts_citations:
        return event
    citations = event.data["citations"]
    assert isinstance(citations, list)
    data = {
        **event.data,
        "citations": [
            *citations,
            *(
                citation
                for citation in evidence_citations(tuple(turn.parts_citations.values()))
                if citation not in citations
            ),
        ],
    }
    if turn.parts_unavailable:
        data["parts_search_notice"] = _PARTS_UNAVAILABLE
    return replace(event, data=data)


def _with_answer_status(turn: _Turn, event: AgentEvent) -> AgentEvent:
    sections = event.data["sections"]
    reason = event.data["refusal_reason"]
    assert isinstance(sections, dict)
    assert reason is None or isinstance(reason, str)
    has_manual_citations = bool(event.data["citations"])
    step_sections = (sections.get("checks"), sections.get("repair"))
    status = resolve_answer_status(
        refusal_reason=reason,
        search_failed=turn.low_relevance and not has_manual_citations,
        has_norms_conflict=bool(event.data.get("norms_conflict")),
        diagnostic=event.data["kind"] == "diagnostic",
        has_manual_citations=has_manual_citations,
        has_steps=any(
            section.get("steps") if isinstance(section, dict) else section
            for section in step_sections
        ),
        has_uncited_steps=event.has_uncited_steps,
        removed_numbers=event.removed_numbers,
    )
    nearest = (
        _nearest_fragments(turn.latest_search)
        if status == AnswerStatus.NOT_FOUND
        else []
    )
    return replace(event, data={**event.data, "status": status, "nearest": nearest})


def _nearest_fragments(evidence: Sequence[Evidence]) -> list[JsonValue]:
    nearest: list[JsonValue] = []
    for item in evidence:
        excerpt = item.text[:160]
        # Выдержка остаётся дословной в SSE и после маскирования истории.
        if (
            REFERRAL.search(excerpt)
            or not mask_sensitive_text(item.text).startswith(excerpt)
            or mask_sensitive_text(excerpt) != excerpt
        ):
            continue
        nearest.append(
            {
                "designation": item.designation,
                "pdf_page": item.pdf_pages[0],
                "doc_id": item.doc_id,
                "excerpt": excerpt,
            }
        )
        if len(nearest) == 3:
            break
    return nearest


def _parse_call(call: LLMToolCall, turn: _Turn) -> ToolArgs:
    schema = TOOL_SCHEMAS.get(call.name)
    if schema is None:
        raise _ToolRejected("Такого инструмента нет.")
    try:
        result = schema.model_validate_json(call.arguments, strict=True)
        if isinstance(result, ToolArgs):
            return result
    except ValidationError as error:
        if call.name == FINAL_ANSWER.name:
            turn.error_details.append(
                f"Аргументы final_answer не прошли проверку ({validation_detail(error, schema)})."
            )
        raise _ToolRejected("Аргументы инструмента не соответствуют схеме.") from None
    raise _ToolRejected("Аргументы инструмента не соответствуют схеме.")


def _tool_message(call: LLMToolCall, data: JsonValue) -> LLMMessage:
    return {
        "role": "tool",
        "tool_call_id": call.id,
        "content": json.dumps(data, ensure_ascii=False),
    }


def _diagnosis_for_prompt(diagnosis: Diagnosis) -> dict[str, JsonValue]:
    return {
        **diagnosis.model_dump(
            mode="json",
            include=Diagnosis.model_fields.keys()
            - {"description", "anomaly_title", "model_version"},
        ),
        "description": sanitize_external_text(diagnosis.description).for_prompt(
            sensor=True
        ),
        "anomaly_title": (
            sanitize_external_text(diagnosis.anomaly_title).for_prompt(sensor=True)
            if diagnosis.anomaly_title
            else None
        ),
    }


def _evidence_for_prompt(evidence: Evidence) -> dict[str, JsonValue]:
    fields = (
        evidence.designation,
        evidence.section,
        evidence.context,
        evidence.text,
    )
    return {
        "chunk_id": evidence.chunk_id,
        "doc_id": evidence.doc_id,
        "pdf_pages": list(evidence.pdf_pages),
        "engines": list(evidence.engines),
        "variant_note": evidence.variant_note,
        "source_mode": {
            "operation": "эксплуатация/ТО",
            "repair": "ремонт-сборка",
            "bench": "стендовые испытания",
        }.get(evidence.source_mode or ""),
        "fragment": sanitize_external_text(
            "\n".join(value for value in fields if value)
        ).for_prompt(),
    }


def _with_simplified_notice(event: AgentEvent) -> AgentEvent:
    sections = event.data["sections"]
    assert isinstance(sections, dict)
    key = "observations" if event.data["kind"] == "diagnostic" else "answer"
    return replace(
        event,
        data={
            **event.data,
            "sections": {**sections, key: f"{_SIMPLIFIED}\n\n{sections[key]}"},
        },
    )


def _with_conflicts(
    event: AgentEvent, conflicts: Sequence[tuple[SourcedNorm | SourcedCondition, ...]]
) -> AgentEvent:
    rows = [entry for entries in conflicts for entry in entries]
    citations = event.data["citations"]
    assert isinstance(citations, list)
    for entry in rows:
        for citation in evidence_citations((entry.source,)):
            if citation not in citations:
                citations.append(citation)
    return replace(
        event, data={**event.data, "norms_conflict": [entry.as_row() for entry in rows]}
    )


def _answer_event(
    answer: FinalAnswerArgs,
    evidence: Sequence[Evidence] = (),
    *,
    refusal: Refusal | None = None,
    checked: CheckedSections | None = None,
) -> AgentEvent:
    return AgentEvent(
        "answer",
        {
            "kind": answer.kind,
            "sections": {**checked.sections}
            if checked is not None
            else answer.sections.model_dump(exclude_none=True),
            "citations": evidence_citations(checked.evidence if checked else evidence),
            "refusal_reason": refusal.reason if refusal else None,
        },
        removed_numbers=bool(checked and checked.unsupported),
        has_uncited_steps=bool(checked and checked.has_uncited_steps),
    )


def _direct_answer(
    message: str, evidence: Sequence[Evidence] = (), *, refusal: Refusal | None = None
) -> AgentEvent:
    return _answer_event(
        FinalAnswerArgs(
            kind="direct", sections=AnswerSections(answer=message), evidence_ids=()
        ),
        evidence,
        refusal=refusal,
    )


def _done(
    rounds: int, usage: LLMUsage, error_details: Sequence[str] = ()
) -> AgentEvent:
    return AgentEvent(
        "done",
        {
            "rounds": rounds,
            "usage": {
                "prompt": usage.prompt,
                "completion": usage.completion,
                "cached_tokens": usage.cached_tokens,
                "cost": str(usage.cost) if usage.cost is not None else None,
            },
        },
        error_detail=" ".join(dict.fromkeys(error_details)) or None,
    )
