"""Проверка работ по предписаниям из руководства."""

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

from pydantic import BaseModel, StrictBool

from mechanic.domain.models import Evidence, NonEmptyText
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.verifier import verify_answer

from .source_terms import term_keys

_LIST_ITEM = re.compile(r"(?:^|\n)\s*(?:\d+[.)]|\d+(?:\.\d+)+\.?|[•−-])\s+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z«])|\n\s*\n")
_JOIN = re.compile(
    r"[,;]\s*(?:(?:и|затем|или)\s+)?|\s+(?:и|затем|или)\s+", re.IGNORECASE
)
_DESCRIPTION = re.compile(
    r"\b(?:установлен\w*|расположен\w*|размещ[её]н\w*|находится)\b", re.IGNORECASE
)
_CONTENTS = re.compile(r"\bсодержание\b|\bоглавление\b|\.{3,}\s*\d", re.IGNORECASE)
_NOMINAL_BODY = re.compile(
    r":\s*\S|\b(?:следует|необходимо|нужно|проводится|выполняется|производится)\b",
    re.IGNORECASE,
)
_CONDITION_START = re.compile(
    r"\b(?:при|если|когда|пока|перед|после|без|до|в\s+случае)\b|"
    r"\b(?:на\s+(?:горяч|холод|прогрет|остыв)\w*|прежде\s+чем)",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    rf"[,;]|{_CONDITION_START.pattern}|\b(?:чтобы|долж(?:ен|н[аоы])\s+быть)\b",
    re.IGNORECASE,
)
_REQUIRED = re.compile(r"\bдолж(?:ен|н[аоы])\s+быть\s*$", re.IGNORECASE)
_MODAL = re.compile(
    r"\b(?:следует|необходимо|нужно|надо|требуется|должен|должна|должны)\s*$",
    re.IGNORECASE,
)
_CONDITION_WORDS = re.compile(r"[\w-]+|[<>≤≥=+%°]")
_NORM = re.compile(
    r"\bдолжн[оаы]\s+быть\s+(?=(?:\d|в\s+пределах|не\s+(?:менее|более|ниже|выше)))",
    re.IGNORECASE,
)
_PASSIVE = re.compile(r"(?:проверен|отрегулирован)[аоы]?", re.IGNORECASE)
_NEGATED = re.compile(
    r"\b(?:не(?:\s+(?:следует|допускается|нужно|надо|требуется))?|нельзя|запрещается)\s*$",
    re.IGNORECASE,
)
_NEGATED_NOUN = re.compile(
    r"\bне\s+(?:проводится|выполняется|производится|нужн\w*|требуется|предусмотрен\w*)\b",
    re.IGNORECASE,
)
_REFERENCE = re.compile(r"\b(?:его|е[её]|их)\b", re.IGNORECASE)
_FILLER = term_keys(
    "необходимо следует нужно регламент руководство выполняется производится его их узел узла узлы"
)
_GENERIC_INSPECTION = term_keys("состояние внешний визуально визуальный общий")


class ActionForms(BaseModel, extra="forbid", frozen=True):
    verbs: NonEmptyText
    nouns: NonEmptyText
    ticket: StrictBool = True


class _Action(NamedTuple):
    kind: str
    target: set[str]
    terms: set[str]
    conditions: frozenset[tuple[str, ...]] = frozenset()


class Prescription(NamedTuple):
    source: Evidence
    text: str
    action: _Action


def _statements(text: str) -> Iterable[tuple[str, bool]]:
    for index, item in enumerate(_LIST_ITEM.split(text)):
        for position, sentence in enumerate(_SENTENCE.split(item)):
            if sentence.strip():
                yield sentence.strip(), index > 0 and position == 0


def _conditions(before: str, after: str) -> frozenset[tuple[str, ...]]:
    return frozenset(
        tuple(_CONDITION_WORDS.findall(text[start.start() :].casefold().replace("ё", "е")))
        for text in (_MODAL.sub("", before.strip()), after)
        if (start := _CONDITION_START.search(text)) is not None
    )


class ProcedureActions:
    def __init__(self, forms: Mapping[str, ActionForms]) -> None:
        self._verbs = self._compile(forms, "verbs")
        self._nouns = self._compile(forms, "nouns")
        self._repair_groups = frozenset(name for name, form in forms.items() if form.ticket)

    def is_repair(self, prescription: Prescription) -> bool:
        return prescription.action.kind in self._repair_groups

    def _work_actions(self, work: str) -> Iterable[tuple[str, tuple[_Action, ...]]]:
        for statement, _ in _statements(work):
            for clause in self._clauses(statement):
                yield clause, tuple(self._actions(clause, named_work=True))

    def contains_check(self, work: str) -> bool:
        return any(
            action.kind not in self._repair_groups
            for _, actions in self._work_actions(work)
            for action in actions
        )

    def is_repair_work(self, work: str) -> bool:
        clauses = tuple(self._work_actions(work))
        return bool(clauses) and all(
            actions and all(action.kind in self._repair_groups for action in actions)
            for _, actions in clauses
        )

    @staticmethod
    def _compile(forms: Mapping[str, ActionForms], name: str) -> re.Pattern[str]:
        groups = "|".join(
            f"(?P<{action}>{getattr(form, name)})" for action, form in forms.items()
        )
        return re.compile(rf"\b(?:{groups})\b", re.IGNORECASE)

    def _clauses(self, sentence: str) -> Iterable[str]:
        start = 0
        for match in _JOIN.finditer(sentence):
            head, tail = sentence[start : match.start()], sentence[match.end() :]
            if (
                match[0].startswith(";")
                or (
                    (self._verbs.search(head) or self._nouns.match(head))
                    and (self._verbs.match(tail) or self._nouns.match(tail))
                )
                or _DESCRIPTION.search(tail.split(",", 1)[0])
            ):
                yield head.strip()
                start = match.end()
        yield sentence[start:].strip()

    def _actions(self, text: str, *, named_work: bool) -> Iterable[_Action]:
        matches = []
        for match in self._verbs.finditer(text):
            prefix = text[: match.start()].strip()
            if _NEGATED.search(prefix):
                continue
            if _PASSIVE.fullmatch(match[0]):
                if _REQUIRED.search(prefix):
                    matches.append(match)
            elif not prefix or _CONDITION_START.match(prefix) or _MODAL.search(prefix):
                matches.append(match)
        if (
            not matches
            and (named_work or _NOMINAL_BODY.search(text))
            and not _NEGATED_NOUN.search(text)
            and (noun := self._nouns.match(text))
        ):
            matches.append(noun)
        for match in matches:
            assert match.lastgroup is not None
            before, after = text[: match.start()], text[match.end() :].strip()
            subject = before if _PASSIVE.fullmatch(match[0]) else after
            yield _Action(
                match.lastgroup,
                term_keys(_CONDITION.split(subject, maxsplit=1)[0]) - _FILLER,
                term_keys(f"{before} {after}") - _FILLER,
                _conditions(before, after),
            )
        # Численное «давление масла … должно быть» задаёт применимый контрольный замер.
        if not matches and (norm := _NORM.search(text)):
            subject = text[: norm.start()]
            yield _Action(
                "check",
                term_keys(_CONDITION.split(subject, maxsplit=1)[0]),
                term_keys(subject),
            )

    def prescriptions(
        self, evidence: Iterable[Evidence], nodes: Sequence[str]
    ) -> tuple[Prescription, ...]:
        node_terms = tuple(filter(None, (term_keys(node) for node in nodes)))
        result = []
        for source in evidence:
            if len(source.pdf_pages) != 1 or _CONTENTS.search(source.section or ""):
                continue
            section_terms = term_keys(source.section or "")
            text = sanitize_external_text(source.text).text
            title, newline, body = text.partition("\n")
            if (
                newline
                and title.strip().casefold() == (source.section or "").casefold()
            ):
                text = body
            for line, listed in _statements(text):
                if _CONTENTS.search(line):
                    continue
                previous: _Action | None = None
                for clause in self._clauses(line):
                    for action in self._actions(clause, named_work=listed):
                        target, terms = action.target, action.terms
                        if previous is not None and _REFERENCE.search(clause):
                            target, terms = (
                                target | previous.target,
                                terms | previous.terms,
                            )
                        previous = action._replace(target=target, terms=terms)
                        for node in node_terms:
                            if node <= section_terms and (
                                node & target
                                or action.kind == "inspect"
                                and target <= _GENERIC_INSPECTION
                            ):
                                target, terms = target | node, terms | node
                        if any(node <= target for node in node_terms):
                            result.append(
                                Prescription(
                                    source, clause, action._replace(target=target, terms=terms)
                                )
                            )
        return tuple(result)

    def supports(self, work: str, prescriptions: Sequence[Prescription]) -> bool:
        found = False
        for clause, actions in self._work_actions(work):
            if not actions or any(
                not action.target
                or not any(
                    action.kind == item.action.kind
                    and action.target <= item.action.target
                    and action.terms <= item.action.terms
                    and action.conditions == item.action.conditions
                    and verify_answer(
                        clause,
                        cited_chunk_ids=(item.source.chunk_id,),
                        evidence=(item.source,),
                    ).ok
                    for item in prescriptions
                )
                for action in actions
            ):
                return False
            found = True
        return found
