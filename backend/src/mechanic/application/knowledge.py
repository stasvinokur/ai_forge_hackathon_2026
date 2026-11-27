"""Порт поиска по руководствам для выбранного двигателя."""

from typing import Annotated, Protocol

from pydantic import BaseModel, Field

from mechanic.domain.models import Evidence, NonEmptyText, PdfPage


class ManufacturerContact(BaseModel, extra="forbid", frozen=True):
    organization: NonEmptyText
    page: PdfPage
    chunk_id: NonEmptyText
    quote: NonEmptyText


class FaultTerms(BaseModel, extra="forbid", frozen=True):
    common: Annotated[tuple[NonEmptyText, ...], Field(min_length=1)]
    by_engine: dict[NonEmptyText, tuple[NonEmptyText, ...]]


class KnowledgeSearchPort(Protocol):
    async def search(self, query: str, engine: str, k: int = 5) -> list[Evidence]:
        """Возвращает до k фрагментов двигателя и сырые оценки, если они доступны."""
        ...


class ManualPagePort(Protocol):
    def read_page(
        self, doc_id: str, pdf_page: int, engine: str
    ) -> tuple[Evidence, ...]:
        """Возвращает фрагменты страницы PDF, применимые к двигателю."""
        ...
