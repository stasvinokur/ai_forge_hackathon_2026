"""Решения об отказе по двигателю, применимости и оценкам поиска."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from mechanic.application.knowledge import FaultTerms
from mechanic.domain.models import Evidence, ManualPage
from mechanic.domain.rules.applicability import (
    INAPPLICABLE_TICKET,
    ApplicabilityMatrix,
    check_applicability,
    inapplicable_code_message,
)
from mechanic.domain.rules.numbers import extract_quantities

FAULT_CODE = re.compile(r"(?<!\w)F(?:0[1-9]|1[0-4])(?!\w)", re.IGNORECASE)
REFERRAL = re.compile(
    r"\b(?:обрат\w*|обраща\w*|переда\w*|проконсульт\w*|консультаци\w*|соглас\w*|свяж\w*|"
    r"уточн\w*|доверь\w*|посет\w*|направ\w*|отвез\w*|достав\w*|"
    r"приглас\w*)\b[^.!?\n]{0,100}"
    r"\b(?:(?:авто)?сервис\w*|сто|дилер\w*|мастер\w*|эксперт\w*|специалист\w*|"
    r"профессионал\w*|механик\w*|производител\w*|изготовител\w*|"
    r"техподдержк\w*|служб\w*\s+(?:технической\s+)?поддержки)\b|"
    r"\b(?:провести|проводить|проведите|выполнить|выполнять|выполните|"
    r"произвести|производить)\b[^.!?\n]{0,100}\b(?:в|через)\s+"
    r"(?:(?:специализированн\w*|авторизованн\w*|официальн\w*)\s+)+"
    r"(?:мастерск\w*|сервис\w*|дилер\w*)\b",
    re.IGNORECASE,
)
_MANUAL = r"(?:в\s+(?:(?:этом|данном|предоставленном|найденном)\s+)?руководств\w*)"
_MISSING = (
    r"(?:нет|отсутству(?:ет|ют)|не\s+(?:найден\w*|нашл\w*|указан\w*|указыва\w*|"
    r"привед[её]н\w*|привод(?:ится|ятся)|описан\w*|описыва\w*))"
)
_DOCUMENTED_ITEM = (
    r"(?:ответ\w*|информаци\w*|сведени\w*|данн(?:ые|ых)|указани\w*|инструкци\w*|"
    r"описани\w*|упоминани\w*|процедур\w*|поряд(?:ок|ка)|настрой\w*|способ\w*|методик\w*|"
    r"функци[ияй])"
)
_MODIFIER = r"(?:(?:так\w*|эт\w*|точн\w*|конкретн\w*|явн\w*|как\w*-либо)\s+){0,2}"
_MANUAL_GAP = re.compile(
    rf"\b{_MANUAL}\b[^.!?\n;]{{0,120}}"
    rf"(?:\b{_MISSING}\s+{_MODIFIER}{_DOCUMENTED_ITEM}\b|"
    rf"\b{_DOCUMENTED_ITEM}\s+{_MISSING}\b|\bнет\s+ни\b|"
    r"\b(?:этого|такого)\s+нет\b|"
    r"\bне\s+(?:описан\w*|описыва\w*|привед[её]н\w*|привод(?:ится|ятся))\b)|"
    rf"\b{_MISSING}\s+{_MANUAL}\b|"
    rf"\bруководство\s+не\s+содержит\s+{_MODIFIER}{_DOCUMENTED_ITEM}\b",
    re.IGNORECASE,
)
_MISSING_TOPIC = re.compile(
    rf"\b{_MANUAL}\b[^.!?\n;]{{0,120}}\b{_DOCUMENTED_ITEM}\b"
    rf"\s+(?:(?:об?|по|для)\s+[^.!?\n;]{{1,110}}?|и\s+{_DOCUMENTED_ITEM})"
    rf"\s+{_MISSING}(?=\s*(?:[.!?,:;—–-]|$))",
    re.IGNORECASE,
)
_DASH = r"[-‐‑–—]"
_ENGINE_ALIASES = {
    "ямз": "ямз",
    "yamz": "ямз",
    "змз": "змз",
    "zmz": "змз",
    "камаз": "камаз",
    "kamaz": "камаз",
    "ммз": "ммз",
    "mmz": "ммз",
    "зил": "зил",
    "zil": "зил",
    "газ": "газ",
    "gaz": "газ",
    "cummins": "cummins",
    "камминз": "cummins",
    "камминс": "cummins",
    "каминс": "cummins",
    "mercedes": "mercedes",
    "мерседес": "mercedes",
    "man": "man",
    "ман": "man",
    "volvo": "volvo",
    "вольво": "volvo",
    "scania": "scania",
    "скания": "scania",
    "скани": "scania",
    "deutz": "deutz",
    "дойц": "deutz",
    "дойтц": "deutz",
    "weichai": "weichai",
    "вэйчай": "weichai",
    "вейчай": "weichai",
    "perkins": "perkins",
    "перкинс": "perkins",
    "умз": "умз",
    "umz": "умз",
    "ваз": "ваз",
    "vaz": "ваз",
    "тмз": "тмз",
    "tmz": "тмз",
}
_ENGINE_NOUN = r"(?:двигател[ьяюеями]+|мотор[а-я]*|дизел[ьяюеями]+)"
_MODEL_LABEL = r"(?:(?:модел\w*|сери\w*|типа)\s+)?"
_MODEL_ID = (
    rf"(?:[a-zа-я]{{1,6}}\s*{_DASH}?\s*)?\d+[a-zа-я0-9]*"
    r"(?:[.,]\d+[a-zа-я0-9]*)*"
)
_MAKES = "|".join(sorted(_ENGINE_ALIASES, key=len, reverse=True))
_ENGINE_MAKE = re.compile(
    rf"\b(?P<make>{_MAKES})(?P<suffix>овск[а-я]+|овец|а|е|у|ом|ы|и)?"
    rf"(?:\s*{_DASH}?\s*{_MODEL_LABEL}(?P<model>{_MODEL_ID}))?(?!\w)",
    re.IGNORECASE,
)
_CONTEXT_MODEL = re.compile(
    rf"\b{_ENGINE_NOUN}\s+{_MODEL_LABEL}"
    rf"(?:(?P<make>[a-zа-яё]{{2,16}})(?:\s*{_DASH}\s*|\s+))?"
    rf"(?P<model>(?:[a-zа-я]{{1,6}}{_DASH}?)?\d+[a-zа-я0-9]*"
    r"(?:[.,]\d+[a-zа-я0-9]*)*)(?!\w)",
    re.IGNORECASE,
)
_ENGINE_CONTEXT = re.compile(rf"\b{_ENGINE_NOUN}\s+$", re.IGNORECASE)
_ORDINAL_MODEL = re.compile(
    rf"\b(?:на|для|у)\s+(\d{{3,}}){_DASH}(?:м|го|му)\b"
    r"(?!\s+(?:километр|час|минут|секунд|метр|оборот|страниц|цикл|этап|шаг|режим)\w*)",
    re.IGNORECASE,
)
_MODEL_LETTERS = str.maketrans("abcehkmoptxy", "авсенкмортху")
_INJECTOR_CHECK = re.compile(
    r"\b(?:проверить|проверять|осмотреть|диагностировать)\s+"
    r"(?:(?:штатн\w*|топливн\w*|исправност\w*|работоспособност\w*)\s+)*форсунк\w*\b"
    r"|\b(?:исправн\w*|работа\w*|жив\w*)\s+ли\s+(?:штатн\w*\s+)?форсунк\w*\b",
    re.IGNORECASE,
)
_CARBURETOR_PART = re.compile(
    r"\b(?:карбюратор|корпус|жикл[её]р|распылител)\w*\b", re.IGNORECASE
)
_TURBO_ALIAS = re.compile(r"\bтурбин(?:а|у|ы|е|ой|ою)\b", re.IGNORECASE)
_COMPONENT_INSPECTION = re.compile(
    r"\bкак\s+(?:можно\s+)?(?:проверить|осмотреть|оценить|понять|определить)\b",
    re.IGNORECASE,
)


def _model_key(model: str) -> str:
    return (
        re.sub(rf"\s|{_DASH}", "", model.casefold())
        .replace(",", ".")
        .translate(_MODEL_LETTERS)
    )


def _is_quantity(text: str, start: int) -> bool:
    return any(match.start == 0 for match in extract_quantities(text[start:]))


@dataclass(frozen=True, slots=True)
class Refusal:
    reason: Literal[
        "unsupported_engine",
        "different_engine",
        "inapplicable",
        "low_relevance",
        "insufficient_data",
    ]
    message: str
    reference: ManualPage | None = None


def reports_missing_information(text: str) -> bool:
    first_statement = re.split(r"(?<=[.!?])\s+|\n", text.strip(), maxsplit=1)[0]
    # Точки внутри обозначений руководств не прерывают проверку предложения.
    first_statement = re.sub(r"(?<=\d)\.(?=\d)", "-", first_statement)
    return bool(_MANUAL_GAP.search(first_statement) or _MISSING_TOPIC.search(first_statement))


@dataclass(frozen=True, slots=True)
class ComponentAnswer:
    message: str
    reference: ManualPage


INSUFFICIENT_DATA = Refusal(
    "insufficient_data",
    "В руководстве нет ответа на этот вопрос. "
    "Сверьте модель двигателя с карточкой машины. "
    "Сфотографируйте маркировку узла и зафиксируйте наблюдаемый симптом.",
)
LOW_RELEVANCE = Refusal(
    "low_relevance",
    INSUFFICIENT_DATA.message,
)
OPERATION_NEXT_STEP = (
    "В руководстве нет разрешения на перегон в этих условиях. "
    "Зафиксируйте показания приборов на стоянке и проверьте условия буксировки по руководству."
)
OPERATION_DATA_MISSING = Refusal(
    "insufficient_data",
    OPERATION_NEXT_STEP,
)
TOWING_DATA_MISSING = Refusal(
    "insufficient_data",
    "В руководстве нет правила буксировки для этих условий.",
)


@dataclass(frozen=True, slots=True)
class RefusalPolicy:
    min_bm25_score: float | None = None
    min_cosine_similarity: float | None = None

    def check_question(
        self,
        question: str,
        engine: str,
        manuals_by_engine: Mapping[str, frozenset[str]],
        matrix: ApplicabilityMatrix,
        fault_terms: Mapping[str, FaultTerms],
    ) -> Refusal | ComponentAnswer | None:
        refusal = self.check_engine(question, engine, manuals_by_engine)
        if refusal is not None:
            return refusal
        codes = {match[0].upper() for match in FAULT_CODE.finditer(question)}
        for code, applicability in matrix.get(engine, {}).items():
            if applicability.applicable:
                continue
            terms = fault_terms.get(code)
            if code in codes:
                return self.check_applicability(engine, code, matrix)
            if (
                code == "F08"
                and applicability.ref
                and "карбюратор" in applicability.reason.casefold()
                and _INJECTOR_CHECK.search(question)
                and not _CARBURETOR_PART.search(question)
            ):
                return ComponentAnswer(
                    "В штатной комплектации у этого двигателя карбюраторная система питания. "
                    "Отдельных форсунок впрыска у неё нет. Если речь о детали карбюратора, "
                    "уточните, какую деталь или какой симптом нужно проверить.",
                    applicability.ref,
                )
            if (terms is not None and _mentions_node(question, terms, engine)) or (
                code == "F09" and _TURBO_ALIAS.search(question)
            ):
                # Вопрос о проверке узла допускает справочный ответ о комплектации.
                # Запрос неприменимого норматива и явный код требуют отказа.
                if applicability.ref and _COMPONENT_INSPECTION.search(question):
                    return ComponentAnswer(applicability.reason, applicability.ref)
                return self.check_applicability(engine, code, matrix)
        return None

    @staticmethod
    def check_engine(
        text: str, engine: str, manuals_by_engine: Mapping[str, frozenset[str]]
    ) -> Refusal | None:
        known = {
            name: (
                _ENGINE_ALIASES[match["make"].casefold()],
                _model_key(match["model"]),
            )
            for name in manuals_by_engine
            if (match := _ENGINE_MAKE.fullmatch(name)) and match["model"]
        }
        mentions = _engine_mentions(text)
        applicable = manuals_by_engine.get(engine)
        if not applicable or any(
            not any(_matches_engine(mention, candidate) for candidate in known.values())
            for mention in mentions
        ):
            return Refusal(
                "unsupported_engine", "В базе нет руководства для указанного двигателя."
            )
        if mentions and (
            engine not in known
            or any(not _matches_engine(mention, known[engine]) for mention in mentions)
        ):
            return Refusal(
                "different_engine",
                "Выберите машину с двигателем, о котором спрашиваете.",
            )
        return None

    def check_applicability(
        self, engine: str, code: str, matrix: ApplicabilityMatrix
    ) -> Refusal | None:
        applicability = check_applicability(engine, code, matrix)
        if applicability is None or applicability.applicable:
            return None
        return Refusal(
            "inapplicable",
            f"{inapplicable_code_message(engine, code)} {INAPPLICABLE_TICKET}.",
            applicability.ref,
        )

    def accepts_search(self, evidence: Sequence[Evidence]) -> bool:
        thresholds = (
            (self.min_bm25_score, (item.bm25_score for item in evidence)),
            (self.min_cosine_similarity, (item.cosine_similarity for item in evidence)),
        )
        enabled = [(limit, scores) for limit, scores in thresholds if limit is not None]
        return bool(evidence) and (
            not enabled
            or any(
                any(score is not None and score >= limit for score in scores)
                for limit, scores in enabled
            )
        )


def _engine_mentions(text: str) -> set[tuple[str, str]]:
    mentions = set()
    for match in _ENGINE_MAKE.finditer(text):
        make = _ENGINE_ALIASES[match["make"].casefold()]
        model = match["model"] or ""
        if model and _is_quantity(text, match.start("model")):
            model = ""
        if (
            match["make"].casefold() in {"газ", "man"}
            and not model
            and not match["make"].isupper()
            and not (match["suffix"] or "").casefold().startswith("овск")
            and not _ENGINE_CONTEXT.search(text[: match.start()])
        ):
            continue
        mentions.add((make, _model_key(model)))
    for match in _CONTEXT_MODEL.finditer(text):
        raw_make = match["make"] or ""
        make = _ENGINE_ALIASES.get(raw_make.casefold())
        raw_model = match["model"]
        if raw_make and make is None and raw_make.islower() and raw_model.isdecimal():
            continue
        if (
            not FAULT_CODE.fullmatch(raw_model)
            and len(raw_model) >= 3
            and not _is_quantity(text, match.start("model"))
        ):
            mentions.add((make or raw_make.casefold(), _model_key(raw_model)))
    mentions.update(("", match[1]) for match in _ORDINAL_MODEL.finditer(text))
    return mentions


def _matches_engine(mention: tuple[str, str], engine: tuple[str, str]) -> bool:
    make, model = mention
    return (not make or make == engine[0]) and (
        not model
        or model == engine[1]
        or model == re.split(r"[^\d]", engine[1], maxsplit=1)[0]
    )


def _mentions_node(question: str, terms: FaultTerms, engine: str) -> bool:
    # Первый общий термин называет узел. Другие могут описывать детали разных
    # узлов, например «форсунка» есть и у дизельного, и у бензинового двигателя.
    node = terms.common[0].removeprefix("система ")
    for term in (node, *terms.by_engine.get(engine, ())):
        ending = r"(?:а|у|ом|е|ы|ов)?" if len(term) >= 6 else ""
        if re.search(
            rf"(?<!\w){re.escape(term)}{ending}(?!\w)", question, re.IGNORECASE
        ):
            return True
    return False
