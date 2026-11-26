"""Цикл инструментария и проверки ответа для одного хода."""

import json
import re
from collections.abc import AsyncIterator, Mapping, Sequence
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

from .events import AgentEvent
from .prompts import SYSTEM_PROMPT
from .refusal import (
    FAULT_CODE,
    INSUFFICIENT_DATA,
    LOW_RELEVANCE,
    Refusal,
    RefusalPolicy,
)
from .tools import (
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
)

_MAX_ROUNDS = 6
_DRAFT_REQUEST = re.compile(
    r"(?:^|[.!?]\s+|\s+и\s+)(?:пожалуйста,?\s+|(?:можешь|можете)\s+)?"
    r"(?:(?:созда(?:й(?:те)?|ть)|подготов(?:ь(?:те)?|ить)|оформ(?:и(?:те)?|ить)|"
    r"сдела(?:й(?:те)?|ть))(?:,?\s+пожалуйста,?)?\s+(?:черновик\s+)?заявк[уи]|"
    r"(?:нужна|нужен)\s+(?:черновик\s+)?заявк[аи])(?=\s*[.!?,;]|\s*$|\s+(?:на|по|для)\b)",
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
    evidence: dict[str, Evidence] = field(default_factory=dict)
    diagnosis: Diagnosis | None = None
    low_relevance: bool = False
    history_read: bool = False
    draft: TicketDraft | None = None
    rounds: int = 0
    usage: LLMUsage = field(default_factory=lambda: LLMUsage(0, 0, 0, Decimal(0)))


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
    ) -> AsyncIterator[AgentEvent]:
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

        turn = _Turn(
            TurnContext(vehicle, session_id, user.login, user.role),
            draft_requested or _requests_draft(question),
            inspection_confirmed,
        )
        try:
            async for event in self._run(turn, question):
                yield event
        except (ExternalServiceError, NotFound) as error:
            yield AgentEvent("error", {"message": str(error)})
        yield _done(turn.rounds, turn.usage)

    async def _run(self, turn: _Turn, question: str) -> AsyncIterator[AgentEvent]:
        context = turn.context
        refusal = self._refusal_policy.check_question(
            question,
            context.engine,
            self._manuals_by_engine,
            self._applicability,
            self._fault_terms,
        )
        if refusal is not None:
            yield self._refusal_answer(turn, refusal)
            return

        session = context.session_id or "не выбрана"
        draft_access = (
            "разрешён по просьбе механика" if turn.draft_requested else "не запрошен"
        )
        messages: list[LLMMessage] = [
            {
                "role": "system",
                "content": (
                    f"{SYSTEM_PROMPT}\nМашина: {context.vehicle.vehicle_id}. Двигатель: {context.engine}. "
                    f"Сессия: {session}. Черновик: {draft_access}."
                ),
            },
            {"role": "user", "content": question},
        ]
        tools = (
            TOOLS
            if turn.draft_requested
            else tuple(tool for tool in TOOLS if tool.name != "draft_ticket")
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
                    turn, messages, (FINAL_ANSWER,), FINAL_ANSWER.name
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
                {"role": "assistant", "content": None, "tool_calls": result.tool_calls}
            )
            for call in result.tool_calls:
                try:
                    if final_only and call.name != FINAL_ANSWER.name:
                        raise _ToolRejected("Завершите ход через final_answer.")
                    args = _parse_call(call)
                    yield AgentEvent("tool_started", {"tool": call.name})
                    if isinstance(args, FinalAnswerArgs):
                        async for event in self._finish(turn, messages, call, args):
                            yield event
                        return
                    outcome = await self._execute(turn, args)
                except (_ToolRejected, TicketPolicyError) as error:
                    outcome = _ToolResult({"error": str(error)})
                for event in outcome.events:
                    yield event
                if outcome.answer is not None:
                    if isinstance(outcome.answer, Refusal):
                        yield self._refusal_answer(turn, outcome.answer)
                    else:
                        yield outcome.answer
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
        result = await self._llm.chat(messages, tools, choice)
        previous, current = turn.usage, result.usage
        turn.usage = LLMUsage(
            previous.prompt + current.prompt,
            previous.completion + current.completion,
            previous.cached_tokens + current.cached_tokens,
            previous.cost + current.cost
            if previous.cost is not None and current.cost is not None
            else None,
        )
        return result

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
        if turn.diagnosis is not None:
            return _ToolResult(_diagnosis_for_prompt(turn.diagnosis))
        raw = await self._diagnostics.diagnose(context.vehicle.vehicle_id, session_id)
        if (raw.vehicle_id, raw.session_id) != (context.vehicle.vehicle_id, session_id):
            raise ContractError("Сервис диагностики вернул результат другой проверки.")
        diagnosis, detected = sanitize_diagnosis(raw)
        verdict = assess_verdict(
            context.vehicle, diagnosis, self._applicability, self._thresholds
        )
        turn.diagnosis = diagnosis
        payload = diagnosis.model_dump(
            mode="json",
            include=Diagnosis.model_fields.keys() - {"description", "model_version"},
        )
        if diagnosis.anomaly_title:
            payload["anomaly_title"] = (
                sanitize_external_text(diagnosis.anomaly_title).text or None
            )
        events = [AgentEvent("verdict", {**payload, **verdict.model_dump(mode="json")})]
        if detected:
            events.append(
                AgentEvent(
                    "injection_warning",
                    {
                        "message": "В описании проверки обнаружена посторонняя команда. Она проигнорирована."
                    },
                )
            )
        answer = None
        if verdict.color == VerdictColor.GREY:
            answer = _answer_event(
                FinalAnswerArgs(
                    kind="diagnostic",
                    sections=AnswerSections(observations=" ".join(verdict.reasons)),
                    evidence_ids=(),
                )
            )
        elif (
            diagnosis.status == DiagnosisStatus.ANOMALY
            and diagnosis.anomaly_type is not None
        ):
            answer = self._refusal_policy.check_applicability(
                context.engine, diagnosis.anomaly_type, self._applicability
            )
        data = _diagnosis_for_prompt(diagnosis)
        data["verdict"] = verdict.model_dump(mode="json")
        return _ToolResult(data, tuple(events), answer)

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
        evidence = tuple(
            item
            for item in self._pages.read_page(doc_id, pdf_page, engine)
            if item.doc_id == doc_id
            and pdf_page in item.pdf_pages
            and engine in item.engines
        )
        turn.evidence.update((item.chunk_id, item) for item in evidence)
        return evidence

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
            (AgentEvent("ticket_draft", turn.draft.model_dump(mode="json")),),
        )

    async def _finish(
        self,
        turn: _Turn,
        messages: list[LLMMessage],
        call: LLMToolCall,
        answer: FinalAnswerArgs,
    ) -> AsyncIterator[AgentEvent]:
        refusal = (
            LOW_RELEVANCE
            if turn.low_relevance and not turn.evidence
            else INSUFFICIENT_DATA
        )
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
                "error": "Исправь ответ. Убери неподтверждённые числа и неизвестные ссылки. "
                "Используй только показанные фрагменты. Если данных мало, укажи refusal_reason.",
                "unsupported_numbers": numbers,
                "unknown_evidence_ids": list(verification.unknown_chunk_ids),
            }
            messages.append(_tool_message(call, correction))
            yield AgentEvent("tool_started", {"tool": FINAL_ANSWER.name})
            try:
                result = await self._chat(
                    turn, messages, (FINAL_ANSWER,), FINAL_ANSWER.name
                )
                if len(result.tool_calls) == 1:
                    amended = _parse_call(result.tool_calls[0])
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
        return _answer_event(
            FinalAnswerArgs(
                kind="direct",
                sections=AnswerSections(answer=refusal.message),
                evidence_ids=(),
            ),
            evidence,
            refusal=refusal,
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


def _parse_call(call: LLMToolCall) -> ToolArgs:
    schema = TOOL_SCHEMAS.get(call.name)
    if schema is None:
        raise _ToolRejected("Такого инструмента нет.")
    try:
        result = schema.model_validate_json(call.arguments, strict=True)
        if isinstance(result, ToolArgs):
            return result
    except ValidationError:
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
            "citations": [
                {
                    "designation": item.designation,
                    "pdf_page": page,
                    "doc_id": item.doc_id,
                    "chunk_id": item.chunk_id,
                }
                for item in evidence
                for page in dict.fromkeys(item.pdf_pages)
            ],
            "refusal_reason": refusal.reason if refusal else None,
        },
    )


def _done(rounds: int, usage: LLMUsage) -> AgentEvent:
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
    )
