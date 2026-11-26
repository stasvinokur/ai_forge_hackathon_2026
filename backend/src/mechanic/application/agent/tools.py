"""Схемы инструментов. Все идентификаторы проверяются в контексте хода."""

from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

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


class SearchPartsArgs(ToolArgs):
    designation: Annotated[str, Field(min_length=1, max_length=80)]


class DraftTicketArgs(ToolArgs):
    conclusion: NonEmptyText
    operations: Annotated[tuple[NonEmptyText, ...], Field(min_length=1)]
    evidence_ids: Annotated[tuple[NonEmptyText, ...], Field(min_length=1)]
    spare_parts: tuple[NonEmptyText, ...] = ()


class DirectSections(ToolArgs, extra="ignore"):
    answer: NonEmptyText | None = None


class AnswerSections(ToolArgs):
    answer: NonEmptyText | None = None
    observations: NonEmptyText | None = None
    hypotheses: NonEmptyText | None = None
    checks: NonEmptyText | None = None
    repair: NonEmptyText | None = None
    limitations: NonEmptyText | None = None


class FinalAnswerArgs(ToolArgs):
    kind: Literal["direct", "diagnostic"] = Field(
        description="Вид ответа задан для хода."
    )
    sections: AnswerSections = Field(
        description="Для direct — только answer. Для diagnostic — обязательно observations, "
        "остальные диагностические разделы по необходимости."
    )
    evidence_ids: tuple[NonEmptyText, ...] = Field(
        description="Массив chunk_id из результатов инструментов. При отсутствии ссылок — []."
    )
    refusal_reason: NonEmptyText | None = Field(
        default=None,
        description="Заполняй только при отказе. Для обычного ответа пропусти.",
    )
    operation_decision: bool = Field(
        default=False,
        description="Передай true для любого решения о движении, выпуске на маршрут или способе перемещения, даже при отказе.",
    )

    @field_validator("sections", mode="before")
    @classmethod
    def select_direct_section(cls, value: object, info: ValidationInfo) -> object:
        # Модель может прислать вспомогательные разделы по привычной схеме.
        # Прямой ответ читается и проверяется только из явно заполненного answer.
        if info.data.get("kind") == "direct" and isinstance(value, dict):
            return {"answer": value["answer"]} if "answer" in value else {}
        return value

    @model_validator(mode="after")
    def validate_sections(self) -> Self:
        if self.refusal_reason is not None:
            return self
        sections = self.sections.model_dump(exclude_none=True)
        if self.kind == "direct" and sections.keys() != {"answer"}:
            raise ValueError("Для прямого ответа заполните только sections.answer.")
        if self.kind == "diagnostic" and (
            "answer" in sections or "observations" not in sections
        ):
            raise ValueError(
                "Для диагноза заполните sections.observations и не заполняйте sections.answer.",
            )
        return self


class DirectFinalAnswerArgs(ToolArgs):
    kind: Literal["direct"]
    sections: DirectSections = Field(
        description="Помести весь текст ответа в answer. При отказе передай пустой объект."
    )
    evidence_ids: tuple[NonEmptyText, ...] = Field(
        description="Массив chunk_id, подтверждающих ответ. Если ссылок нет — []."
    )
    refusal_reason: NonEmptyText | None = Field(
        default=None, description="Только при отказе. Для обычного ответа пропусти."
    )
    operation_decision: bool = Field(
        default=False,
        description=FinalAnswerArgs.model_fields["operation_decision"].description,
    )

    @model_validator(mode="after")
    def validate_sections(self) -> Self:
        if self.refusal_reason is None and self.sections.answer is None:
            raise ValueError("Заполните sections.answer.")
        return self


FINAL_ANSWER = LLMTool(
    "final_answer",
    "Завершает ход. Текст прямого ответа передай в sections.answer, "
    "объяснение проверки — в sections.observations и нужных соседних полях.",
    FinalAnswerArgs,
)
DIRECT_FINAL_ANSWER = LLMTool(
    FINAL_ANSWER.name,
    "Даёт прямой ответ в sections.answer с подтверждающими chunk_id в evidence_ids.",
    DirectFinalAnswerArgs,
)
TOOLS = (
    LLMTool(
        "get_diagnosis",
        "Получает результат выбранной проверки и применимые нормативы с источниками.",
        GetDiagnosisArgs,
    ),
    LLMTool(
        "search_manual", "Ищет фрагменты руководств двигателя машины.", SearchManualArgs
    ),
    LLMTool(
        "read_page", "Читает конкретную страницу руководства двигателя.", ReadPageArgs
    ),
    LLMTool(
        "search_parts",
        "Ищет предложения в интернете, если механик просит найти, где купить деталь. "
        "Сначала получи фрагмент через search_manual или read_page. Передай только точное "
        "обозначение детали из фрагмента, вместе с суффиксом. Подтверди его фрагментом "
        "в итоговом ответе. Предложения и сообщение о недоступности покажет интерфейс. "
        "Не переноси ссылки, цены, наличие и другие данные из выдачи в текст ответа или в заявку.",
        SearchPartsArgs,
    ),
    LLMTool(
        "get_vehicle_history",
        "Читает проверки машины до выбранной включительно и связанные заявки и черновики. "
        "Показывает даты, коды, наблюдения и состояния заявок. "
        "Используй для вопросов о прошлых проверках, заявках и связи с текущей проверкой.",
        ToolArgs,
    ),
    LLMTool(
        "draft_ticket",
        "Готовит черновик заявки по явной просьбе механика.",
        DraftTicketArgs,
    ),
    FINAL_ANSWER,
)
TOOL_SCHEMAS = {tool.name: tool.parameters for tool in TOOLS}


def validation_detail(error: ValidationError, schema: type[BaseModel]) -> str:
    """Возвращает только имена объявленных полей и коды проверок."""
    problems = set()
    for item in error.errors(
        include_input=False, include_context=False, include_url=False
    ):
        field = item["loc"][0] if item["loc"] else None
        code = item["type"]
        if (
            schema in (FinalAnswerArgs, DirectFinalAnswerArgs)
            and field is None
            and code == "value_error"
        ):
            field = "sections"
            code = "invalid_for_kind"
        problems.add(f"{field} ({code})" if field in schema.model_fields else code)
    return ", ".join(sorted(problems))
