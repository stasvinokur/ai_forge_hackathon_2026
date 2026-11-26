"""Схемы инструментов. Все идентификаторы проверяются в контексте хода."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from mechanic.application.ports import LLMTool
from mechanic.domain.models import NonEmptyText, PdfPage


class ToolArgs(BaseModel, extra="forbid"):
    pass


class GetDiagnosisArgs(ToolArgs):
    session_id: NonEmptyText


class SearchManualArgs(ToolArgs):
    query: NonEmptyText


class ReadPageArgs(ToolArgs):
    doc_id: NonEmptyText
    pdf_page: PdfPage


class DraftTicketArgs(ToolArgs):
    conclusion: NonEmptyText
    operations: Annotated[tuple[NonEmptyText, ...], Field(min_length=1)]
    evidence_ids: Annotated[tuple[NonEmptyText, ...], Field(min_length=1)]
    spare_parts: tuple[NonEmptyText, ...] = ()


class AnswerSections(ToolArgs):
    answer: NonEmptyText | None = None
    observations: NonEmptyText | None = None
    hypotheses: NonEmptyText | None = None
    checks: NonEmptyText | None = None
    repair: NonEmptyText | None = None
    limitations: NonEmptyText | None = None


class FinalAnswerArgs(ToolArgs):
    kind: Literal["direct", "diagnostic"]
    sections: AnswerSections
    evidence_ids: tuple[NonEmptyText, ...]
    refusal_reason: NonEmptyText | None = None

    @model_validator(mode="after")
    def validate_sections(self) -> Self:
        if self.refusal_reason is not None:
            return self
        sections = self.sections.model_dump(exclude_none=True)
        if self.kind == "direct" and sections.keys() != {"answer"}:
            raise ValueError("Для прямого ответа заполните только раздел answer.")
        if self.kind == "diagnostic" and (
            "answer" in sections or "observations" not in sections
        ):
            raise ValueError(
                "Для объяснения проверки заполните раздел observations и нужные разделы."
            )
        return self


FINAL_ANSWER = LLMTool(
    "final_answer", "Завершает ход структурированным ответом.", FinalAnswerArgs
)
TOOLS = (
    LLMTool(
        "get_diagnosis", "Получает результат выбранной проверки.", GetDiagnosisArgs
    ),
    LLMTool(
        "search_manual", "Ищет фрагменты руководств двигателя машины.", SearchManualArgs
    ),
    LLMTool(
        "read_page", "Читает конкретную страницу руководства двигателя.", ReadPageArgs
    ),
    LLMTool("get_vehicle_history", "Читает историю проверок машины.", ToolArgs),
    LLMTool(
        "draft_ticket",
        "Готовит черновик заявки по явной просьбе механика.",
        DraftTicketArgs,
    ),
    FINAL_ANSWER,
)
TOOL_SCHEMAS = {tool.name: tool.parameters for tool in TOOLS}
