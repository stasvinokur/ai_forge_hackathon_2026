"""Оценка поиска по контрольным вопросам проекта «Цифровой механик»."""

import argparse
import asyncio
import json
import logging
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Literal, Never
from unicodedata import normalize

import httpx
import yaml
from pydantic import BaseModel, Field, TypeAdapter

from mechanic.application.errors import NotFound
from mechanic.application.knowledge import KnowledgeSearchPort
from mechanic.domain.models import Evidence, NonEmptyText, PdfPage
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.numbers import Quantity, extract_quantities
from mechanic.domain.rules.verifier import source_quantities
from mechanic.infrastructure.data.vehicles import JsonVehicleRepo
from mechanic.infrastructure.rag.chunking import ChunkRecord
from mechanic.infrastructure.rag.embeddings import (
    EmbeddingError,
    EmbeddingSettings,
    OllamaEmbeddings,
)
from mechanic.infrastructure.rag.hybrid import HybridSearch

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
BASELINE = EVAL_DIR / "reports/2026-11-26-retrieval.json"
TOP_K = 10
M1_TOTAL = 10
M1_REQUIRED = 9
FORMULATIONS = {"original": "Основная", "paraphrase": "Перефразировка"}


class ExpectedRef(BaseModel):
    doc_id: NonEmptyText
    pages: list[PdfPage] = Field(min_length=1)


class Question(BaseModel):
    id: int
    vehicle_id: NonEmptyText
    engine: NonEmptyText
    question: NonEmptyText
    paraphrase: NonEmptyText
    expected: Literal["answer", "refuse"]
    expected_answer: NonEmptyText
    expected_refs: list[ExpectedRef]
    key_facts: list[NonEmptyText]
    comment: str | None = None


class EvalSearch(HybridSearch):
    """Использует ранжирование HybridSearch в обоих режимах замера."""

    def __init__(self, embedder: OllamaEmbeddings, *, use_embeddings: bool) -> None:
        super().__init__(ROOT / "data/index", ROOT / "config/manuals.yaml", embedder)
        self._use_embeddings = use_embeddings

    async def _vector_rank(
        self, query: str, chunks: Sequence[ChunkRecord]
    ) -> list[int]:
        if not self._use_embeddings:
            return []
        ranking = await super()._vector_rank(query, chunks)
        if not ranking:
            raise EmbeddingError(
                "Для замера hybrid нужны векторный индекс и доступный эмбеддер Ollama."
            )
        return ranking


@dataclass(frozen=True)
class ChunkHit:
    chunk_id: str
    doc_id: str
    pdf_pages: tuple[int, ...]
    section: str | None


@dataclass(frozen=True)
class RetrievalResult:
    first_match_rank: int | None
    top_5: list[ChunkHit]
    fact_chunks: dict[str, list[str]]

    def hit_at(self, k: int) -> bool:
        return self.first_match_rank is not None and self.first_match_rank <= k


@dataclass(frozen=True)
class QuestionResult:
    question: Question
    runs: dict[str, dict[str, RetrievalResult]]


def read_questions() -> list[Question]:
    data = yaml.safe_load((EVAL_DIR / "golden.yaml").read_text(encoding="utf-8"))
    questions = TypeAdapter(list[Question]).validate_python(data)
    if len({question.id for question in questions}) != len(questions):
        raise ValueError("В golden set повторяются номера вопросов.")
    if sum(bool(question.expected_refs) for question in questions) != M1_TOTAL:
        raise ValueError("Для оценки M1 нужно 10 вопросов с эталонными страницами.")
    return questions


async def measure(
    search: KnowledgeSearchPort, query: str, engine: str, question: Question
) -> RetrievalResult:
    expected_pages = {
        (ref.doc_id, page) for ref in question.expected_refs for page in ref.pages
    }
    hits = await search.search(query, engine, k=TOP_K)
    first_match = next(
        (
            rank
            for rank, hit in enumerate(hits, start=1)
            if any((hit.doc_id, page) in expected_pages for page in hit.pdf_pages)
        ),
        None,
    )
    return RetrievalResult(
        first_match_rank=first_match,
        top_5=[
            ChunkHit(hit.chunk_id, hit.doc_id, hit.pdf_pages, hit.section)
            for hit in hits[:5]
        ],
        fact_chunks=cover_facts(question.key_facts, hits[:5]),
    )


def cover_facts(facts: list[str], chunks: Sequence[Evidence]) -> dict[str, list[str]]:
    covered: dict[str, list[str]] = {fact: [] for fact in facts}
    if not covered:
        return covered
    requirements = {fact: _fact_requirement(fact) for fact in covered}
    for hit in chunks:
        quantities = source_quantities(hit.text, hit.context or "")
        clean = _plain_text(sanitize_external_text(hit.text).text)
        for fact, requirement in requirements.items():
            found = (
                requirement in quantities
                if isinstance(requirement, Quantity)
                else requirement.search(clean) is not None
            )
            if found:
                covered[fact].append(hit.chunk_id)
    return covered


def _fact_requirement(fact: str) -> Quantity | re.Pattern[str]:
    numbers = extract_quantities(fact)
    if len(numbers) == 1 and numbers[0].text == fact:
        return numbers[0].quantity
    return re.compile(rf"(?<!\w){re.escape(_plain_text(fact))}(?!\w)")


def _plain_text(text: str) -> str:
    return " ".join(normalize("NFKC", text).casefold().split())


async def evaluate(
    questions: list[Question], settings: EmbeddingSettings
) -> list[QuestionResult]:
    vehicles = JsonVehicleRepo(settings.vehicles_path)
    engines = {q.id: vehicles.get_vehicle(q.vehicle_id).engine_model for q in questions}
    for question in questions:
        if engines[question.id] != question.engine:
            raise ValueError(
                f"Двигатель в вопросе №{question.id} расходится с карточкой ТС."
            )

    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        embedder = OllamaEmbeddings(
            client, settings.embed_base_url, settings.embed_model
        )
        searches: dict[str, KnowledgeSearchPort] = {
            "hybrid": EvalSearch(embedder, use_embeddings=True),
            "BM25-only": EvalSearch(embedder, use_embeddings=False),
        }
        results = []
        for question in questions:
            if not question.expected_refs:
                continue
            queries = {"original": question.question, "paraphrase": question.paraphrase}
            runs = {}
            for mode, search in searches.items():
                runs[mode] = {
                    variant: await measure(
                        search, query, engines[question.id], question
                    )
                    for variant, query in queries.items()
                }
            results.append(QuestionResult(question, runs))
    return results


def summarize(results: list[QuestionResult]) -> dict[str, dict[str, dict[str, int]]]:
    return {
        mode: {
            variant: {
                "total": len(results),
                "hit@5": sum(
                    result.runs[mode][variant].hit_at(5) for result in results
                ),
                "hit@10": sum(
                    result.runs[mode][variant].hit_at(10) for result in results
                ),
                "facts": sum(
                    len(result.runs[mode][variant].fact_chunks) for result in results
                ),
                "facts@5": sum(
                    sum(
                        bool(ids)
                        for ids in result.runs[mode][variant].fact_chunks.values()
                    )
                    for result in results
                ),
            }
            for variant in FORMULATIONS
        }
        for mode in results[0].runs
    }


def format_pages(pages: list[int] | tuple[int, ...]) -> str:
    return ", ".join(map(str, pages))


def write_reports(
    questions: list[Question], results: list[QuestionResult], embedding_model: str
) -> bool:
    run_date = date.today().isoformat()
    metrics = summarize(results)
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    before_ranks: dict[tuple[int, str, str], int | None] = {
        (question["id"], mode, variant): run["first_match_rank"]
        for question in baseline["questions"]
        for mode, variants in question["runs"].items()
        for variant, run in variants.items()
    }
    before_facts = {
        (question["id"], mode, variant): run["fact_chunks"]
        for question in baseline["questions"]
        for mode, variants in question["runs"].items()
        for variant, run in variants.items()
    }
    regressions = [
        {"id": result.question.id, "mode": mode, "formulation": variant}
        for result in results
        for mode, variants in result.runs.items()
        for variant, run in variants.items()
        if (before := before_ranks.get((result.question.id, mode, variant))) is not None
        and before <= 5
        and not run.hit_at(5)
    ]
    fact_regressions = [
        {"id": result.question.id, "mode": mode, "formulation": variant, "fact": fact}
        for result in results
        for mode, variants in result.runs.items()
        for variant, run in variants.items()
        for fact, ids in run.fact_chunks.items()
        if not ids
        and before_facts.get((result.question.id, mode, variant), {}).get(fact)
    ]
    m1_hits = metrics["hybrid"]["original"]["hit@5"]
    passed = m1_hits >= M1_REQUIRED
    facts_passed = all(
        counts["facts@5"] == counts["facts"] for counts in metrics["hybrid"].values()
    )
    m1_status = "пройден" if passed else "не пройден"
    verdict = (
        f"Гейт M1 {m1_status}. На основных вопросах hybrid дал hit@5 "
        f"{m1_hits}/{M1_TOTAL} при пороге {M1_REQUIRED}/{M1_TOTAL}."
    )
    excluded = [
        q.model_dump(exclude_none=True) for q in questions if not q.expected_refs
    ]
    payload = {
        "date": run_date,
        "mode": "retrieval",
        "embedding_model": embedding_model,
        "metrics": metrics,
        "comparison": {
            "baseline": BASELINE.name,
            "metrics_before": baseline["metrics"],
            "hit_at_5_regressions": regressions,
            "facts_at_5_regressions": fact_regressions,
        },
        "m1_gate": {"required_hits": M1_REQUIRED, "total": M1_TOTAL, "passed": passed},
        "fact_gate": {"mode": "hybrid", "passed": facts_passed},
        "excluded": excluded,
        "questions": [
            {
                **result.question.model_dump(exclude_none=True),
                "runs": {
                    mode: {variant: asdict(run) for variant, run in variants.items()}
                    for mode, variants in result.runs.items()
                },
            }
            for result in results
        ],
    }
    excluded_ids = ", ".join(f"№{q['id']}" for q in excluded)
    lines = [
        f"# Оценка поиска за {run_date}",
        "",
        f"Гибридный режим использует BM25 и `{embedding_model}`.",
        "Попадание засчитывается по первому фрагменту с совпавшей парой документа и PDF-страницы.",
        (
            "Покрытие фактов — доля key_facts, найденных в первых пяти фрагментах. "
            "Величины сравниваются с учётом единиц, границ и заголовков таблиц."
        ),
        f"Вопросы {excluded_ids} проверяют отказы без эталонных страниц и исключены из метрик.",
        "",
        (
            f"Исходный замер — [отчёт до аудита]({BASELINE.with_suffix('.md').name}). "
            f"Покрытие до изменений рассчитано по сохранённым фрагментам и записано в [JSON]({BASELINE.name})."
        ),
        "",
        "| Режим | Формулировка | hit@5 до → после | hit@10 до → после | Факты@5 до → после |",
        "| --- | --- | --- | --- | --- |",
    ]
    for mode, variants in metrics.items():
        for variant, counts in variants.items():
            total = counts["total"]
            at_5, at_10 = counts["hit@5"], counts["hit@10"]
            facts, covered = counts["facts"], counts["facts@5"]
            label = FORMULATIONS[variant]
            old = baseline["metrics"][mode][variant]
            lines.append(
                f"| {mode} | {label} | {old['hit@5']}/{old['total']} → {at_5}/{total} | "
                f"{old['hit@10']}/{old['total']} → {at_10}/{total} | "
                f"{old['facts@5']}/{old['facts']} → {covered}/{facts} |"
            )
            print(
                f"{mode}, {label.lower()} — hit@5 {at_5}/{total}, hit@10 {at_10}/{total}, "
                f"факты@5 {covered}/{facts}"
            )
    regression_details = ", ".join(
        f"№{item['id']} ({item['mode']}, {FORMULATIONS[item['formulation']].lower()})"
        for item in regressions
    )
    regression_status = (
        f"Потерянные попадания в топ-5 — {regression_details}."
        if regressions
        else "Все прежние попадания в топ-5 сохранены в обоих режимах."
    )
    fact_status = (
        "В hybrid найдены все обязательные факты для обеих формулировок."
        if facts_passed
        else "Гейт фактов hybrid не пройден."
    )
    fact_regression_status = (
        f"Потеряно фактов в топ-5 по сравнению с предыдущим замером — {len(fact_regressions)}."
        if fact_regressions
        else "Все прежние попадания по фактам в топ-5 сохранены."
    )
    lines.extend(["", verdict, regression_status, fact_status, fact_regression_status])
    for result in results:
        q = result.question
        refs = " и ".join(
            f"`{ref.doc_id}` стр. {format_pages(ref.pages)}" for ref in q.expected_refs
        )
        lines.extend(
            [
                "",
                f"## №{q.id}. {q.question}",
                "",
                f"{q.vehicle_id}, {q.engine}. Эталонные страницы — {refs}.",
                "",
                f"Перефразировка — {q.paraphrase}",
                "",
                "| Режим | Формулировка | Первое попадание до → после | Топ-5 после | Факты@5 |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for mode, variants in result.runs.items():
            for variant, run in variants.items():
                top = "<br>".join(
                    f"{rank}. `{hit.doc_id}` стр. {format_pages(hit.pdf_pages)}"
                    for rank, hit in enumerate(run.top_5, start=1)
                )
                before = before_ranks.get((q.id, mode, variant)) or "Вне топ-10"
                first = run.first_match_rank or "Вне топ-10"
                label = FORMULATIONS[variant]
                facts = "<br>".join(
                    f"{fact} — {', '.join(f'`{chunk_id}`' for chunk_id in ids) or 'нет в топ-5'}"
                    for fact, ids in run.fact_chunks.items()
                )
                lines.append(
                    f"| {mode} | {label} | {before} → {first} | {top or 'Нет выдачи'} | {facts or '—'} |"
                )

    path = EVAL_DIR / "reports" / f"{run_date}-retrieval-facts"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.with_suffix(".json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(verdict)
    print(regression_status)
    print(fact_status)
    print(fact_regression_status)
    print(f"Отчёты сохранены в {path.parent.relative_to(ROOT)}/")
    return passed and facts_passed and not regressions and not fact_regressions


class EvalParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.exit(2, "Укажите --mode retrieval. Справка доступна по --help.\n")


def main() -> int:
    parser = EvalParser(description=__doc__, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="Показать справку.")
    parser.add_argument(
        "--mode", required=True, choices=["retrieval"], help="Режим оценки."
    )
    parser.parse_args()
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    logging.getLogger("bm25s").setLevel(logging.WARNING)
    try:
        questions = read_questions()
        settings = EmbeddingSettings()
        results = asyncio.run(evaluate(questions, settings))
        passed = write_reports(questions, results, settings.embed_model)
    except EmbeddingError as error:
        print(f"Ошибка оценки. {error}", file=sys.stderr)
        return 1
    except NotFound:
        print("Ошибка оценки. В golden set есть ТС без карточки.", file=sys.stderr)
        return 1
    except KeyError, OSError, TypeError, ValueError, yaml.YAMLError:
        print(
            "Ошибка оценки. Проверьте golden set, индекс и пути к данным.",
            file=sys.stderr,
        )
        return 1
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
