"""Проверка и публикация целых шагов с выдержками из источников."""

import re
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from pydantic import JsonValue

from mechanic.application.records import answer_text
from mechanic.domain.models import Evidence, Verdict, VerdictColor
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.verifier import source_quantities, verify_answer

from .events import evidence_citations
from .norm_conflicts import SourcedNorm, source_quote
from .operation import (
    RELEASE_RECOMMENDATION,
    split_statements,
    unsupported_release_prohibition,
)
from .refusal import REFERRAL
from .source_terms import WORD, term_keys
from .tools import FinalAnswerArgs

_STEP_MARKER = r"[ \t]*(?:\d+[.)]|[-•])\s+"
_STEP_SPLIT = re.compile(rf"\n\s*\n|\n(?={_STEP_MARKER})")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])")
_INCOMPLETE = re.compile(
    r"\[не найдено в руководстве\]|"
    r"\d\s*[+−±]\s*(?=(?:мм|см|кПа)\b|[,;.)]|$)|"
    r"Ø\s*\d+(?:[.,]\d+)?\s*[+−±]\s*\d+(?:[.,]\d+)?(?![\d.,])"
    r"(?!\s*(?:мм|см)\b)",
    re.IGNORECASE,
)
_EXCERPT_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z0-9])")
_PRELIMINARY = re.compile(r"\bпредварительн\w*\b", re.IGNORECASE)
_OPERATIONS = (
    re.compile(
        r"\b(?:проверь\w*|провер(?:ить|ять|ка|ки|ке|ку|яют|яется)|свер\w*|"
        r"замер\w*|измер\w*|контрол\w*|убед(?:иться|итесь)|должн\w*\s+быть|следить)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:осмотр\w*|дефектов\w*|осматр\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:замен\w*|смен\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:сним\w*|снят\w*|демонт\w*|выверн\w*|отверн\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:установить|устанавливать|установи(?:те)?|смонтировать)\b", re.IGNORECASE),
    re.compile(r"\b(?:затяг\w*|затян\w*|затяж\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:регулир\w*|отрегулир\w*|регул\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:промы\w*|промыв\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:очист\w*|чист\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:от)?шлиф\w*\b", re.IGNORECASE),
    re.compile(r"\b(?:разоб\w*|разбир\w*|разбор\w*)\b", re.IGNORECASE),
    re.compile(r"\b(?:собрать|соберите|сборк\w*)\b", re.IGNORECASE),
)
_STEP_CONDITION = re.compile(
    r"[,.:]|\b(?:при|после|перед|согласно|если|чтобы|должн\w*)\b|(?<=\s)на\s",
    re.IGNORECASE,
)
_CLAUSE_SPLIT = re.compile(r"\s+(?:и|затем|или)\s+|;", re.IGNORECASE)
_CLAIM_SPLIT = re.compile(rf"{_CLAUSE_SPLIT.pattern}|(?<!\d),\s+", re.IGNORECASE)
_PROHIBITION = re.compile(
    r"\b(?:не|без|нельзя|запрещ\w*|не\s+(?:допускается|следует))\s*$", re.IGNORECASE
)
_GENERIC_TERMS = term_keys(
    "первую очередь работу систему состояние объём причину узел "
    "двигатель прогретом рабочей перед затем далее нужно необходимо следует руководство "
    "параметр показания нормы норму холостого хода минимальной оборотах частоте "
    "менее ниже номинальной"
)
_EXCERPT_LIMIT = 160
SIMPLIFIED_STEP_LIMIT = 300
SIMPLIFIED_STEP_COUNT = 3
_SAFE_INSPECTION = re.compile(
    r"^(?:осмотр(?:ите|еть)\s+наружн\w*|провер(?:ьте|ить)\s+"
    r"(?:уровень масла|маркировку|герметичность соединений))\b",
    re.IGNORECASE,
)
_VEHICLE_GUIDE = r"в\s+инструкции\s+по\s+автомобилю"
_EQUIPMENT_DOCS = r"в\s+документации\s+на\s+(?:установленное\s+)?диагностическое\s+оборудование"
_DOCUMENTATION_CHECK = re.compile(
    r"\b(?:искать|поищите|ищите|проверьте|посмотрите)\b[^.!?;\n]{0,80}?\s+"
    rf"(?P<source>{_VEHICLE_GUIDE}(?:\s+или\s+{_EQUIPMENT_DOCS})?|{_EQUIPMENT_DOCS})\b",
    re.IGNORECASE,
)


class _Part(NamedTuple):
    text: str
    sources: tuple[Evidence, ...]
    unsupported: tuple[str, ...]


class CheckedSections(NamedTuple):
    sections: dict[str, JsonValue]
    evidence: tuple[Evidence, ...]
    unsupported: tuple[str, ...]
    unknown: tuple[str, ...]
    has_uncited_steps: bool
    release_replaced: bool

    @property
    def ok(self) -> bool:
        return not (self.unsupported or self.unknown)


def documentation_next_step(text: str) -> str:
    for statement in split_statements(text):
        if (match := _DOCUMENTATION_CHECK.search(statement)) and not REFERRAL.search(statement):
            source = " ".join(match["source"].lower().split())
            return f"Проверьте, описана ли нужная настройка {source}."
    return ""


def operation_excerpts(
    evidence: Iterable[Evidence],
    *,
    question: str,
    inspection_only: bool = False,
) -> tuple[tuple[Evidence, str], ...]:
    generic = _GENERIC_TERMS | term_keys(
        "какие какой сколько этот вопрос можно нужно показать инструкция шум низкое "
        "проверить проверку осмотреть осмотра начинать начать"
    )
    questions = term_keys(question) - generic
    operations = tuple(pattern for pattern in _OPERATIONS if pattern.search(question))
    candidates = []
    seen = set()
    for item in evidence:
        text = sanitize_external_text(item.text).text
        for sentence in _EXCERPT_SENTENCE.split(text):
            quote = sentence.strip()
            if not quote or len(quote) > SIMPLIFIED_STEP_LIMIT or quote in seen:
                continue
            if unsupported_release_prohibition(quote, (item,)):
                continue
            if REFERRAL.search(quote) or (
                inspection_only and not _SAFE_INSPECTION.match(quote)
            ):
                continue
            keys = term_keys(quote)
            relevance = len(keys & questions)
            if operations and not any(pattern.search(quote) for pattern in operations):
                continue
            if not questions or relevance < min(2, len(questions)):
                continue
            seen.add(quote)
            candidates.append((relevance, item, quote))
    candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    return tuple((item, quote) for _, item, quote in candidates[:SIMPLIFIED_STEP_COUNT])


def with_check_norms(
    checked: CheckedSections, norms: Iterable[SourcedNorm]
) -> CheckedSections:
    """Восстанавливает пропущенные нормы замера из сверенных строк справочника."""
    existing = source_quantities(answer_text(checked.sections))
    steps: list[JsonValue] = []
    sources = {item.chunk_id: item for item in checked.evidence}
    for entry in norms:
        norm, source = entry
        if (
            norm.conditions.casefold().startswith("после длительной эксплуатации")
            or norm.parameter.casefold().startswith("порог сигнала")
            or source.pdf_pages != (norm.ref.page,)
        ):
            continue
        text = f"{norm.conditions.rstrip('.')} — {norm.parameter}: {entry.value} {norm.unit}."
        quantities = source_quantities(text)
        if quantities <= existing or not quantities <= source_quantities(
            source.text, source.context or ""
        ):
            continue
        excerpt = source_quote(source, norm.quote)
        if excerpt is None:
            continue
        (ref,) = evidence_citations((source,))
        assert isinstance(ref, dict)
        steps.append({"text": text, "citations": [{**ref, "excerpt": excerpt}]})
        sources[source.chunk_id] = source
        existing.update(quantities)

    if not steps:
        return checked
    checks = checked.sections.get("checks")
    previous = checks.get("steps") if isinstance(checks, dict) else None
    combined = steps + previous if isinstance(previous, list) else steps
    return checked._replace(
        sections={**checked.sections, "checks": {"steps": combined}},
        evidence=tuple(sources.values()),
    )


def _part(text: str, ids: Sequence[str], evidence: Iterable[Evidence]) -> _Part:
    checked = verify_answer(text, cited_chunk_ids=ids, evidence=evidence)
    numbers = tuple(match.text for match in checked.unsupported_numbers)
    incomplete = tuple(match[0] for match in _INCOMPLETE.finditer(text))
    return _Part(text, checked.cited_evidence, numbers + incomplete)


class _Target(NamedTuple):
    operation: re.Pattern[str] | None
    prohibited: bool
    node: set[str]


def _step_targets(claim: str) -> tuple[_Target, ...]:
    # Отдельно сверяем каждое действие или узел, соединённые союзом.
    # Фразы об условиях замера не подменяют проверяемый параметр.
    targets = []
    current = None
    prohibited = False
    for clause in _CLAIM_SPLIT.split(claim):
        operations = [
            (match.start(), match.end(), pattern)
            for pattern in _OPERATIONS
            if (match := pattern.search(clause))
        ]
        if operations:
            start, end, current = min(operations, key=lambda item: item[0])
            prohibited = bool(_PROHIBITION.search(clause[:start]))
            clause = clause[end:]
        else:
            clause = re.sub(
                r"^\s*(?:на|при)\b[^:]+:\s*", "", clause, flags=re.IGNORECASE
            )
        node = term_keys(_STEP_CONDITION.split(clause.lstrip(" :,-"), maxsplit=1)[0])
        node -= _GENERIC_TERMS | {
            "для",
            "или",
            "над",
            "под",
            "чер",
            "кпа",
            "мин",
            "номи",
        }
        if node or operations:
            targets.append(_Target(current, prohibited, node))
    return tuple(targets)


def _supports_targets(quote: str, targets: tuple[_Target, ...]) -> bool:
    operations: set[tuple[re.Pattern[str], bool]] = set()
    pending = list(targets)
    for clause in _CLAUSE_SPLIT.split(quote):
        explicit = {
            (op, bool(_PROHIBITION.search(clause[: match.start()])))
            for op in _OPERATIONS
            for match in op.finditer(clause)
        }
        operations = explicit or operations
        keys = term_keys(clause)
        pending = [
            target
            for target in pending
            if not (
                target.node
                and target.node <= keys
                and (
                    target.operation is None
                    or (target.operation, target.prohibited) in operations
                )
            )
        ]
    return not pending


def _excerpt(chunk: Evidence, claim: str) -> str:
    text = sanitize_external_text(chunk.text).text
    terms = term_keys(claim)
    quantities = source_quantities(claim)
    targets = _step_targets(claim)
    literal = (
        claim.startswith("> ")
        and "\n".join(line.removeprefix("> ") for line in claim.splitlines()).strip()
        in text
    )
    candidates = []
    for sentence in _EXCERPT_SENTENCE.split(text):
        if not sentence.strip():
            continue
        units = chunk.context or ""
        numeric_norm = (
            not targets
            and bool(quantities)
            and quantities <= source_quantities(sentence, units)
        )
        if not (targets or literal or numeric_norm):
            continue
        # Каждый кандидат остаётся подстрокой исходного предложения.
        for start in (
            0,
            *(word.start() for word in WORD.finditer(sentence) if word.start()),
        ):
            if start and _PROHIBITION.search(sentence[:start]):
                continue
            quote = sentence[start : start + _EXCERPT_LIMIT].strip()
            if quote and quote in chunk.text:
                keys = term_keys(quote)
                if not (literal or numeric_norm or _supports_targets(quote, targets)):
                    continue
                values = (
                    len(quantities & source_quantities(quote, units))
                    if quantities
                    else 0
                )
                if not numeric_norm or values:
                    candidates.append((values, len(terms & keys), len(quote), quote))
    return max(candidates, default=(0, 0, 0, ""))[-1]


def _step_sources(part: _Part) -> tuple[Evidence, ...]:
    if len(part.sources) <= 1:
        return part.sources
    quantities = source_quantities(part.text)
    matched = tuple(
        chunk
        for chunk in part.sources
        if quantities & source_quantities(chunk.text, chunk.context or chunk.text)
    )
    if matched:
        return matched
    terms = term_keys(part.text)
    scores = [
        (
            len(terms & term_keys(chunk.text)),
            chunk,
        )
        for chunk in part.sources
    ]
    score, best = max(scores, key=lambda item: item[0])
    return (best,) if score else ()


def _info_note(sources: Iterable[Evidence]) -> str:
    refs = dict.fromkeys(
        f"{item.designation}, стр. {page}"
        for item in sources
        for page in item.pdf_pages
    )
    return (
        "Шаг с непроверенной величиной пропущен. Точное значение — по руководству, "
        + "; ".join(refs)
        + "."
        if refs
        else "Шаг с непроверенной величиной пропущен. Сверьте точное значение по руководству."
    )


def check_sections(
    answer: FinalAnswerArgs,
    evidence: Iterable[Evidence],
    *,
    verdict: Verdict | None = None,
) -> CheckedSections:
    evidence = tuple(evidence)
    fields = answer.sections
    ids = answer.evidence_ids
    sources = verify_answer("", cited_chunk_ids=ids, evidence=evidence)
    sections: dict[str, JsonValue] = {}
    rejected: list[Evidence] = []
    unsupported = []
    removed = False
    has_uncited_steps = False
    needs_release_note = False
    for name in type(fields).model_fields:
        value = getattr(fields, name)
        if value is None:
            continue
        sentences = split_statements(value)
        if any(REFERRAL.search(sentence) for sentence in sentences):
            sentences = [sentence for sentence in sentences if not REFERRAL.search(sentence)]
            value = "\n".join(sentences)
            if not value:
                continue
        allowed = [
            sentence
            for sentence in sentences
            if not unsupported_release_prohibition(sentence, sources.cited_evidence)
        ]
        if len(allowed) != len(sentences):
            has_uncited_steps = True
            needs_release_note = True
            value = "\n".join(allowed)
            if not value.strip():
                continue
        is_steps = name in ("checks", "repair")
        if verdict is not None and not is_steps:
            statements = split_statements(value)
            consistent = [
                statement
                for statement in statements
                if not _PRELIMINARY.search(statement)
            ]
            if len(consistent) != len(statements):
                value = " ".join(consistent)
                if not value:
                    continue
        if is_steps:
            parts = [
                _part(re.sub(rf"^{_STEP_MARKER}", "", step), ids, evidence)
                for step in _STEP_SPLIT.split(value)
                if step.strip()
            ]
        else:
            part = _part(value, ids, evidence)
            parts = (
                [part]
                if not part.unsupported
                else [
                    _part(text, ids, evidence)
                    for block in _STEP_SPLIT.split(value)
                    for text in (
                        [block]
                        if re.match(_STEP_MARKER, block)
                        else _SENTENCE.split(block)
                    )
                ]
            )
        verified: list[str] = []
        verified_steps: list[JsonValue] = []
        for part in parts:
            if part.unsupported:
                removed = True
                unsupported.extend(part.unsupported)
                rejected.extend(_step_sources(part))
                continue
            if not is_steps:
                verified.append(part.text)
                continue
            citations: list[JsonValue] = []
            supporting: list[Evidence] = []
            for chunk in part.sources:
                if len(chunk.pdf_pages) == 1 and (
                    excerpt := _excerpt(chunk, part.text)
                ):
                    supporting.append(chunk)
                    for citation in evidence_citations((chunk,)):
                        assert isinstance(citation, dict)
                        citations.append({**citation, "excerpt": excerpt})
            if (
                supporting
                and not _part(
                    part.text, tuple(chunk.chunk_id for chunk in supporting), supporting
                ).unsupported
            ):
                verified_steps.append({"text": part.text, "citations": citations})
            else:
                has_uncited_steps = True
        if verified_steps:
            sections[name] = {"steps": verified_steps}
        if verified:
            sections[name] = "\n\n".join(verified)
    if removed:
        name = "answer" if answer.kind == "direct" else "limitations"
        sections[name] = "\n\n".join(
            part for part in (str(sections.get(name, "")), _info_note(rejected)) if part
        )
    if needs_release_note:
        name = "answer" if answer.kind == "direct" else "limitations"
        existing = str(sections.get(name, ""))
        if RELEASE_RECOMMENDATION not in existing:
            sections[name] = "\n\n".join(
                filter(None, (existing, RELEASE_RECOMMENDATION))
            )
    if verdict is not None:
        observations = sections.get("observations")
        if verdict.color == VerdictColor.YELLOW_PRELIMINARY:
            sections["observations"] = "\n\n".join(
                filter(None, (verdict_observation(verdict), str(observations or "")))
            )
        elif observations is None:
            sections["observations"] = verdict_observation(verdict)
    return CheckedSections(
        sections,
        sources.cited_evidence,
        tuple(dict.fromkeys(unsupported)),
        sources.unknown_chunk_ids,
        has_uncited_steps,
        needs_release_note,
    )


def verdict_observation(verdict: Verdict) -> str:
    reasons = " ".join(verdict.reasons)
    if verdict.color == VerdictColor.YELLOW_PRELIMINARY:
        return f"Вердикт предварительный. {reasons}"
    return reasons
