"""Цикл инструментария и проверки ответа для одного хода."""

import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import uuid4

from pydantic import JsonValue, ValidationError

from mechanic.application.errors import ContractError, ExternalServiceError, NotFound
from mechanic.application.knowledge import (
    FaultTerms,
    KnowledgeSearchPort,
    ManualPagePort,
)
from mechanic.application.ports import (
    DiagnosticsPort,
    LLMMessage,
    LLMPort,
    LLMRequestError,
    LLMResult,
    LLMTool,
    LLMToolCall,
    LLMUsage,
    VehicleRepo,
)
from mechanic.domain.models import (
    Diagnosis,
    DiagnosisStatus,
    Evidence,
    Role,
    TicketDraft,
    User,
    Vehicle,
    VerdictColor,
)
from mechanic.domain.norms import Norm
from mechanic.domain.rules.applicability import ApplicabilityMatrix
from mechanic.domain.rules.injection import sanitize_diagnosis, sanitize_external_text
from mechanic.domain.rules.ticket_policy import (
    TicketPolicyError,
    UrgencyRule,
    build_ticket_request,
    supported_spare_parts,
)
from mechanic.domain.rules.triage import TriageThresholds, assess_verdict
from mechanic.domain.rules.verifier import VerificationResult, verify_answer

from .events import AgentEvent, CheckContext, evidence_citations
from .prompts import SYSTEM_PROMPT
from .refusal import (
    FAULT_CODE,
    INSUFFICIENT_DATA,
    LOW_RELEVANCE,
    OPERATION_DATA_MISSING,
    ComponentAnswer,
    Refusal,
    RefusalPolicy,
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
_OPERATION_QUESTION = re.compile(
    r"\b(?:можно\s+ли|разрешено\s+ли|допустимо\s+ли|безопасно\s+ли)\b.*"
    r"\b(?:своим\s+ходом|перегна\w*|перегон\w*)\b",
    re.IGNORECASE | re.DOTALL,
)
_HISTORY_REQUEST = re.compile(
    r"\b(?:истори\w*|динамик\w*|измен\w*\s+(?:показател|результат)\w*|"
    r"(?:прошл|предыдущ)\w*\s+проверк\w*)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class TurnContext:
    vehicle: Vehicle
    session_id: str | None
    login: str
    role: Role

    @property
    def engine(self) -> str:
        return self.vehicle.engine_model


@dataclass(slots=True)
class _Turn:
    context: TurnContext
    draft_requested: bool
    inspection_confirmed: bool
    diagnostic: bool
    operational: bool
    history_requested: bool
    evidence: dict[str, Evidence] = field(default_factory=dict)
    diagnosis: Diagnosis | None = None
    diagnosis_data: dict[str, JsonValue] | None = None
    low_relevance: bool = False
    history_read: bool = False
    draft: TicketDraft | None = None
    rounds: int = 0
    usage: LLMUsage = field(default_factory=lambda: LLMUsage(0, 0, 0, Decimal(0)))
    error_details: list[str] = field(default_factory=list)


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
        thresholds: TriageThresholds,
        urgency_rules: Mapping[str, UrgencyRule],
        norms: Sequence[Norm] = (),
        refusal_policy: RefusalPolicy | None = None,
    ) -> None:
        self._vehicles = vehicles
        self._diagnostics = diagnostics
        self._knowledge = knowledge
        self._pages = pages
        self._llm = llm
        self._manuals_by_engine = manuals_by_engine
        self._applicability = applicability
        self._fault_terms = fault_terms
        self._thresholds = thresholds
        self._urgency_rules = urgency_rules
        self._norms = tuple(norms)
        self._refusal_policy = refusal_policy or RefusalPolicy()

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
    ) -> AsyncGenerator[AgentEvent]:
        """Принимает пользователя и выбор машины от сценария приложения.

        Флаги выставляет сценарий по явному действию пользователя и сохранённому
        подтверждению осмотра для выбранной проверки соответственно.
        """
        try:
            vehicle = self._vehicles.get_vehicle(vehicle_id)
        except NotFound as error:
            yield AgentEvent("error", {"message": str(error)})
            yield _done(0, LLMUsage(0, 0, 0, Decimal(0)))
            return

        draft_requested = draft_requested or _requests_draft(question)
        operational = bool(_OPERATION_QUESTION.search(question))
        turn = _Turn(
            TurnContext(vehicle, session_id, user.login, user.role),
            draft_requested,
            inspection_confirmed,
            draft_requested
            or (not operational and bool(_DIAGNOSIS_REQUEST.search(question))),
            operational,
            bool(_HISTORY_REQUEST.search(question)),
        )
        try:
            async for event in self._run(turn, question, cached_check, announce_check):
                yield event
        except (ExternalServiceError, NotFound) as error:
            yield AgentEvent("error", {"message": str(error)})
        yield _done(turn.rounds, turn.usage, turn.error_details)

    async def _run(
        self,
        turn: _Turn,
        question: str,
        cached_check: CheckContext | None,
        announce_check: bool,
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
                turn, cached_check, announce=announce_check and turn.diagnostic
            )
            for event in outcome.events:
                yield event
            if outcome.answer is not None:
                yield self._outcome_answer(turn, outcome.answer)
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
        instructions = f"Вид ответа на этот ход — {kind}, {sections}."
        if turn.operational:
            instructions += " Если данных недостаточно, решение о перегоне принимает главный механик."
        if turn.diagnosis_data is not None:
            instructions += "\nРезультат выбранной проверки от приложения. Используй его, если он относится к вопросу.\n"
            instructions += json.dumps(turn.diagnosis_data, ensure_ascii=False)
        messages: list[LLMMessage] = [
            {
                "role": "system",
                "content": (
                    f"{SYSTEM_PROMPT}\nМашина: {context.vehicle.vehicle_id}. Двигатель: {context.engine}. "
                    f"Сессия: {session}. Черновик: {draft_access}.\n{instructions}"
                ),
            },
            {"role": "user", "content": question},
        ]
        tools = tuple(
            final_tool if tool.name == FINAL_ANSWER.name else tool
            for tool in TOOLS
            if (tool.name != "draft_ticket" or turn.draft_requested)
            and (tool.name != "get_vehicle_history" or turn.history_requested)
            and (
                tool.name != "get_diagnosis"
                or (turn.diagnostic and context.session_id and cached_check is None)
            )
        )
        # Последний раунд оставляем для исправления чисел. В предпоследнем
        # просим финальный ответ, даже если модель хотела продолжить поиск.
        while turn.rounds < _MAX_ROUNDS - 1:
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
                    yield AgentEvent("tool_started", {"tool": call.name})
                    if isinstance(args, FinalAnswerArgs):
                        if len(result.tool_calls) != 1:
                            raise _ToolRejected(
                                "Прочитайте результаты всех вызовов этого раунда, "
                                "затем вызовите final_answer отдельно."
                            )
                        if args.refusal_reason is None and args.kind != kind:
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
                    if len(result.tool_calls) == 1:
                        raise
                    outcome = _ToolResult({"error": str(error)})
                for event in outcome.events:
                    yield event
                if outcome.answer is not None:
                    yield self._outcome_answer(turn, outcome.answer)
                    return
                messages.append(_tool_message(call, outcome.data))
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
            result = await self._llm.chat(messages, tools, choice)
        except LLMRequestError as error:
            if error.error_detail is not None:
                turn.error_details.append(error.error_detail)
            self._add_usage(turn, error.usage or LLMUsage(0, 0, 0, None))
            raise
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

    async def _execute(self, turn: _Turn, args: ToolArgs) -> _ToolResult:
        if isinstance(args, GetDiagnosisArgs):
            return await self._diagnose(turn, args.session_id)
        if isinstance(args, SearchManualArgs):
            return await self._search(turn, args.query)
        if isinstance(args, ReadPageArgs):
            evidence = self._read_page(turn, args.doc_id, args.pdf_page)
            return _ToolResult([_evidence_for_prompt(item) for item in evidence])
        if isinstance(args, DraftTicketArgs):
            return self._draft(turn, args)
        if not turn.history_requested:
            raise _ToolRejected(
                "История проверок доступна по запросу механика о динамике."
            )
        turn.history_read = bool(turn.context.vehicle.sessions)
        return _ToolResult(
            [
                session.model_dump(
                    mode="json",
                    exclude={"description", "anomaly_title", "model_version"},
                )
                for session in turn.context.vehicle.sessions
            ]
        )

    async def _diagnose(self, turn: _Turn, session_id: str) -> _ToolResult:
        context = turn.context
        if session_id != context.session_id:
            raise _ToolRejected("Укажите выбранную проверку машины.")
        if not turn.diagnostic:
            raise _ToolRejected(
                "Результат проверки запрашивается по команде диагностики."
            )
        if turn.diagnosis_data is not None:
            return _ToolResult(turn.diagnosis_data)
        raw = await self._diagnostics.diagnose(context.vehicle.vehicle_id, session_id)
        if (raw.vehicle_id, raw.session_id) != (context.vehicle.vehicle_id, session_id):
            raise ContractError("Сервис диагностики вернул результат другой проверки.")
        diagnosis, detected = sanitize_diagnosis(raw)
        verdict = assess_verdict(
            context.vehicle, diagnosis, self._applicability, self._thresholds
        )
        return self._use_check(
            turn, CheckContext(diagnosis, verdict, detected), announce=True
        )

    def _use_check(
        self, turn: _Turn, check: CheckContext, *, announce: bool
    ) -> _ToolResult:
        diagnosis, verdict = check.diagnosis, check.verdict
        turn.diagnosis = diagnosis
        data = _diagnosis_for_prompt(diagnosis)
        data["verdict"] = verdict.model_dump(mode="json")
        data["inspection_confirmed"] = turn.inspection_confirmed
        turn.diagnosis_data = data
        if not turn.diagnostic and not turn.operational:
            return _ToolResult(data)

        events = self._check_events(turn, check) if announce else ()
        answer = None
        if turn.diagnostic and verdict.color == VerdictColor.GREY:
            answer = _answer_event(
                FinalAnswerArgs(
                    kind="diagnostic",
                    sections=AnswerSections(observations=" ".join(verdict.reasons)),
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
            answer = _direct_answer(message)
        elif (
            diagnosis.status == DiagnosisStatus.ANOMALY
            and diagnosis.anomaly_type is not None
        ):
            refusal = self._refusal_policy.check_applicability(
                turn.context.engine, diagnosis.anomaly_type, self._applicability
            )
            if refusal is None:
                data["norms"] = self._norms_for_prompt(turn, diagnosis.anomaly_type)
            elif turn.diagnostic:
                answer = refusal
        return _ToolResult(data, events, answer)

    @staticmethod
    def _check_events(turn: _Turn, check: CheckContext) -> tuple[AgentEvent, ...]:
        diagnosis, verdict = check.diagnosis, check.verdict
        payload = diagnosis.model_dump(
            mode="json",
            include=Diagnosis.model_fields.keys() - {"description", "model_version"},
        )
        payload["inspection_confirmed"] = turn.inspection_confirmed
        if diagnosis.anomaly_title:
            payload["anomaly_title"] = (
                sanitize_external_text(diagnosis.anomaly_title).text or None
            )
        events = [
            AgentEvent(
                "verdict", {**payload, **verdict.model_dump(mode="json")}, check=check
            )
        ]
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
        allowed_docs = self._manuals_by_engine[engine]
        by_chunk: dict[str, tuple[Evidence, list[JsonValue]]] = {}
        for norm in self._norms:
            if (
                norm.engine != engine
                or code not in norm.fault_codes
                or norm.ref.doc_id not in allowed_docs
            ):
                continue
            quote = " ".join(norm.quote.split())
            source = next(
                (
                    item
                    for item in self._page_evidence(
                        engine, norm.ref.doc_id, norm.ref.page
                    )
                    if quote in " ".join(item.text.split())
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

    async def _search(self, turn: _Turn, query: str) -> _ToolResult:
        engine = turn.context.engine
        codes = dict.fromkeys(match[0].upper() for match in FAULT_CODE.finditer(query))
        terms = []
        for code in codes:
            if (entry := self._fault_terms.get(code)) is not None:
                terms.extend((*entry.common, *entry.by_engine.get(engine, ())))
        expanded = " ".join((query, *dict.fromkeys(terms)))
        evidence = await self._knowledge.search(expanded, engine)
        allowed_docs = self._manuals_by_engine[engine]
        accepted = [
            item
            for item in evidence
            if item.doc_id in allowed_docs and engine in item.engines
        ]
        if not self._refusal_policy.accepts_search(accepted):
            turn.low_relevance = True
            return _ToolResult({"evidence": [], "message": LOW_RELEVANCE.message})
        turn.evidence.update((item.chunk_id, item) for item in accepted)
        return _ToolResult([_evidence_for_prompt(item) for item in accepted])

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
            item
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
        verification = verify_answer(
            "\n".join((args.conclusion, *args.operations)),
            cited_chunk_ids=args.evidence_ids,
            evidence=turn.evidence.values(),
        )
        if not verification.ok:
            raise _ToolRejected(
                "Проверьте ссылки и величины в черновике по руководству."
            )
        spare_parts = supported_spare_parts(
            args.spare_parts, verification.cited_evidence
        )
        request = build_ticket_request(
            turn.context.vehicle,
            turn.diagnosis,
            matrix=self._applicability,
            thresholds=self._thresholds,
            urgency_rules=self._urgency_rules,
            cited_evidence=verification.cited_evidence,
            conclusion=args.conclusion,
            operations=args.operations,
            spare_parts=spare_parts,
            inspection_confirmed=turn.inspection_confirmed,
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
                    verification.cited_evidence,
                ),
            ),
        )

    async def _finish(
        self,
        turn: _Turn,
        messages: list[LLMMessage],
        call: LLMToolCall,
        answer: FinalAnswerArgs,
        final_tool: LLMTool,
    ) -> AsyncIterator[AgentEvent]:
        refusal = INSUFFICIENT_DATA
        if turn.operational:
            refusal = OPERATION_DATA_MISSING
        elif turn.low_relevance and not turn.evidence:
            refusal = LOW_RELEVANCE
        if answer.refusal_reason is not None:
            yield self._refusal_answer(turn, refusal)
            return
        if answer.kind == "diagnostic" and turn.diagnosis is None:
            raise _ToolRejected(
                "Для объяснения диагноза получите результат выбранной проверки."
            )
        verification = _verify(turn, answer)
        if not verification.ok:
            numbers = list(
                dict.fromkeys(match.text for match in verification.unsupported_numbers)
            )
            correction = {
                "error": "Исправь ответ. Оставь только сведения, нужные для вопроса. "
                "Перепиши неподтверждённые величины в точности как в процитированном фрагменте "
                "либо убери их. Удали неизвестные ссылки. Если данных мало, укажи refusal_reason.",
                "unsupported_numbers": numbers,
                "unknown_evidence_ids": list(verification.unknown_chunk_ids),
            }
            messages.append(_tool_message(call, correction))
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Исправь предыдущий итог по замечаниям проверки. "
                        "Сохрани ответ на исходный вопрос и подтверждённые источники."
                    ),
                }
            )
            yield AgentEvent("tool_started", {"tool": FINAL_ANSWER.name})
            try:
                result = await self._chat(
                    turn, messages, (final_tool,), final_tool.name
                )
                if len(result.tool_calls) == 1:
                    amended = _parse_call(result.tool_calls[0], turn)
                    if (
                        isinstance(amended, FinalAnswerArgs)
                        and amended.kind == answer.kind
                    ):
                        answer = amended
                        verification = _verify(turn, answer)
            except ExternalServiceError, _ToolRejected:
                # Уже полученный ответ можно отдать после локальной очистки.
                pass
        history_answer = (
            turn.history_read
            and not turn.low_relevance
            and answer.kind == "direct"
            and not answer.evidence_ids
        )
        if answer.refusal_reason is not None or (
            not verification.cited_evidence and not history_answer
        ):
            yield self._refusal_answer(turn, refusal)
            return
        sections = _redact(turn, answer) if verification.unsupported_numbers else None
        yield _answer_event(answer, verification.cited_evidence, sections=sections)

    def _refusal_answer(self, turn: _Turn, refusal: Refusal) -> AgentEvent:
        evidence: tuple[Evidence, ...] = ()
        if refusal.reference is not None:
            ref = refusal.reference
            evidence = self._read_page(turn, ref.doc_id, ref.page)
        return _direct_answer(refusal.message, evidence, refusal=refusal)

    def _outcome_answer(self, turn: _Turn, answer: AgentEvent | Refusal) -> AgentEvent:
        return (
            self._refusal_answer(turn, answer)
            if isinstance(answer, Refusal)
            else answer
        )


def _requests_draft(question: str) -> bool:
    # Прямая команда или отдельная просьба в составном запросе. Отрицание
    # и обсуждение процитированной команды не дают разрешения на черновик.
    text = re.sub(r'«[^»]*»|"[^"]*"|`[^`]*`', "", question.strip())
    if re.search(
        r"\b(?:не|нельзя)\s+\w+\s+(?:черновик\s+)?заявк\w*", text, re.IGNORECASE
    ):
        return False
    return _DRAFT_REQUEST.search(text) is not None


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
        "fragment": sanitize_external_text(
            "\n".join(value for value in fields if value)
        ).for_prompt(),
    }


def _verify(turn: _Turn, answer: FinalAnswerArgs) -> VerificationResult:
    return verify_answer(
        "\n\n".join(answer.sections.model_dump(exclude_none=True).values()),
        cited_chunk_ids=answer.evidence_ids,
        evidence=turn.evidence.values(),
    )


def _redact(turn: _Turn, answer: FinalAnswerArgs) -> dict[str, str]:
    sections: dict[str, str] = answer.sections.model_dump(exclude_none=True)
    for name, section in sections.items():
        result = verify_answer(
            section,
            cited_chunk_ids=answer.evidence_ids,
            evidence=turn.evidence.values(),
        )
        for match in reversed(result.unsupported_numbers):
            section = f"{section[: match.start]}[не найдено в руководстве]{section[match.end :]}"
        sections[name] = section
    return sections


def _answer_event(
    answer: FinalAnswerArgs,
    evidence: Sequence[Evidence] = (),
    *,
    refusal: Refusal | None = None,
    sections: dict[str, str] | None = None,
) -> AgentEvent:
    return AgentEvent(
        "answer",
        {
            "kind": answer.kind,
            "sections": {**sections}
            if sections is not None
            else answer.sections.model_dump(exclude_none=True),
            "citations": evidence_citations(evidence),
            "refusal_reason": refusal.reason if refusal else None,
        },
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
