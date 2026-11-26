"""Чанки из очищенных страниц PDF с сохранением границ источника."""

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby, takewhile
from typing import TypedDict

from .page_cleanup import PageRecord

# Приближение для технического текста без зависимости от токенизатора модели.
_TARGET_CHARACTERS = 900 * 4
_MAX_CHARACTERS = 1200 * 4
_MAX_TITLE_CHARACTERS = 240
_INTRO = "Вводная часть"
_TOC_ENTRY = re.compile(r"\.{4,}|…{2,}")
_NUMBERED_HEADING = re.compile(r"^\d{1,2}\.\d{1,2}\.?\s+[А-ЯЁA-Z]")
_MAIN_HEADING = re.compile(r"^[1-9]\d?\s+[А-ЯЁ][а-яё]")
_NAMED_HEADING = re.compile(
    r"^(?:приложени[ея]\b|(?:возможные )?неисправности\b|"
    r"содержание$|оглавление$|введение$|техническая характеристика\b|"
    r"сборка двигателя$|разборка двигателя$|генератор$|стартер$|"
    r"датчик аварийного давления масла$|"
    r"система (?:смазки|охлаждения|питания) двигателя$)",
    re.IGNORECASE,
)
_INLINE_HEADING = re.compile(r"^(Контроль за работой|Остановка двигателя)\.")
_POINT_START = re.compile(r"^(?:\d+[.)]|\d+(?:\.\d+)+\.?)\s+")
_PARAGRAPH_START = re.compile(r"^(?:[-–—•\uf02d]\s+|Примечани[ея]\b)", re.IGNORECASE)
_SENTENCE_END = re.compile(
    r"(?<!\b[А-ЯЁA-Z])(?<!\bрис)(?<!\bтабл)[.!?][»”)]?$", re.IGNORECASE
)
_TABLE_LABEL = re.compile(
    r"^(?:(?P<continued>продолжение|окончание)\s+)?"
    r"таблиц[аы]\s+(?P<number>(?:[а-яёa-z]\.)?\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)
_TABLE_NOTE = re.compile(r"^примечани[ея]\b", re.IGNORECASE)
_TORQUE_CONNECTION = r"(?:резь\s?бовое соединение|наименование соединения)"
_DEFECT_TABLE_START = re.compile(
    r"номер\s+дефекта\s+позиция\s+на рисунке", re.IGNORECASE
)
# В повёрнутых таблицах РК ЯМЗ-236 данные порой вклиниваются между заголовками.
_DEFECT_TABLE_HEADER = (
    "Номер дефекта",
    "Позиция на рисунке",
    "Возможный дефект",
    "Способ установления дефекта и средства контроля",
    "Размер или параметр, мм",
    "номинальный",
    "предельно допустимый без ремонта",
    "для ремонта",
    "Заключение",
)
_TABLE_COLUMNS = tuple(
    re.compile(pattern.replace(" ", r"\s+"), re.IGNORECASE)
    for pattern in (
        rf"{_TORQUE_CONNECTION} момент затяжки,?(?: н·м(?: \(кгс·м\))?)?",
        rf"момент(?: затяжки,?)? {_TORQUE_CONNECTION} (?:затяжки, )?н·м(?: \(кгс·м\))?",
        (
            r"номер дефекта позиция на рисунке возможный дефект"
            r" способ установления дефекта и средства контроля"
            r" размер или параметр, мм заключение номинальный предельно допустимый"
            r"(?: без ремонта для ремонта)?"
        ),
        (
            r"(?:причин[аы](?: неисправности)?|вероятная причина|неисправность)"
            r" (?:способ|метод) устранения"
        ),
        r"раздел внешнее проявление неисправности",
        r"обозначение комплекта состав комплекта размер",
        (
            r"(?:показатели модели двигателей|модели двигателей показатели)"
            r"(?: ямз[-–]\d+[а-яё0-9]+)+"
        ),
        (
            r"наименование смазочных материалов позиция на рис\.\s?2 место смазки"
            r" летом зимой количество точек смазки указание о выполнении работ"
            r" периодичность в часах работы"
        ),
        (
            r"обозначение наименование материал длина l в свободном состоянии"
            r" по чертежу, мм осевая сила пружины по чертежу, f \(кгс\)"
            r" длина l1 при деформации под действием осевой силы, мм"
            r" по чертежу допустимая без ремонта"
        ),
        r"контролируемые параметры номинальный размер, мм предельно-допустимый размер, мм",
        (
            r"предельно-до- номинальный контролируемые параметры пустимый раз-"
            r" размер, мм мер, мм"
        ),
        (
            r"(?:ямз-[\d-]+ )?основные параметры (?:ямз-[\d,-]* )*и характеристики"
            r"(?: (?:ямз-[\d,-]+|\d{3}[\d-]*))+"
        ),
        r"номер предприятие- марка масла стандарта изготовитель",
        (
            r"модель комплектность изделия, на которые силового модель модель"
            r" устанавливаются силовые агрегата, коробки сцепления"
            r" агрегаты, двигатели\.\s*комплектация передач"
        ),
        r"наименование модуль данных",
    )
)
_TABLE_UNIT = re.compile(
    r"(?:единиц[аы] измерения|н[· ]?м|кгс|кпа|кн|мм|об/мин)\b.*", re.IGNORECASE
)
# В этих приложениях продолжения размечены только шапкой или извлечены
# с перемешанными строками. Концы диапазонов включают последние строки таблиц.
_TORQUE_TABLES = {
    ("yamz236_re", 68): (69, "Моменты затяжки основных резьбовых соединений"),
    ("yamz236_rk", 286): (
        287,
        "Приложение B - Моменты затяжки основных резьбовых соединений",
    ),
    ("zmz5234_rk", 137): (
        140,
        "ПРИЛОЖЕНИЕ 1 · Моменты затяжки основных резьбовых соединений",
    ),
    ("zmz409_rk", 230): (
        234,
        "ПРИЛОЖЕНИЕ 5 · Моменты затяжки резьбовых соединений двигателя",
    ),
}
_MENTIONS_238 = re.compile(
    r"\b(?:ЯМ[З3]\s*[-‐‑–—]?\s*238[А-ЯЁ0-9]*|"
    r"238(?:[А-ЯЁ]+\d*)?(?!\w|[.\-]\d))\b",
    re.IGNORECASE,
)
_MENTIONS_V8 = re.compile(r"\b[VВ]\s*[-‐‑–—]?\s*8\b", re.IGNORECASE)
_YAMZ_VARIANT_SCOPE = re.compile(
    r"^(?:\d+[.)]\s*)?(?:на\s+(?:машине\s+с\s+)?|для\s+)двигател\w+"
    r"\s+ЯМ[З3]\s*[-‐‑–—]?\s*238",
    re.IGNORECASE,
)
_ZMZ_VARIANT_SCOPE = re.compile(
    r"(?P<condition>\(\s*)?\bтолько\s+(?:для\s+|на\s+)?"
    r"(?:автомобил\w+\s+УАЗ\s+с\s+установленным\s+)?"
    r"(?:двигател\w+\s+)?(?:ЗМЗ\s*[-–—]?\s*)?(?P<model>4090[45])\.10\b",
    re.IGNORECASE,
)
_PARTIAL_40905 = re.compile(
    r"\bчаст[ьи]\s+двигател\w+\s+(?:ЗМЗ[-–— ]*)?40905\.10\b", re.IGNORECASE
)
_YAMZ_VARIANTS = re.compile(r"\bЯМ[З3]\s*[-‐‑–—]?\s*(23[68])", re.IGNORECASE)
_YAMZ_TABLE_MODELS = re.compile(r"^(23[68])[А-ЯЁ]+[А-ЯЁ0-9-]*\s", re.MULTILINE)


class ChunkRecord(TypedDict):
    chunk_id: str
    doc_id: str
    engines: list[str]
    pdf_pages: list[int]
    section_title: str
    module_code: str | None
    variant_flags: list[str]
    context: str
    text: str
    search_text: str


def applicable_engines(chunk: ChunkRecord) -> tuple[str, ...]:
    """Уточняет применимость всего фрагмента по тексту и метаданным."""
    flags = chunk["variant_flags"]
    engines = tuple(dict.fromkeys(chunk["engines"]))
    if chunk["doc_id"] == "zmz409_rk":
        scoped = {
            f"ЗМЗ-{flag.removeprefix('only_')}.10"
            for flag in flags
            if flag.startswith("only_")
        }
        return tuple(engine for engine in engines if not scoped or engine in scoped)
    if chunk["doc_id"] == "yamz236_re":
        title = chunk["section_title"]
        title_models = set(_YAMZ_VARIANTS.findall(title))
        text = chunk["text"]
        table_models = (
            set(_YAMZ_TABLE_MODELS.findall(text))
            if title.startswith("НАЗНАЧЕНИЕ И ОСОБЕННОСТИ КОМПЛЕКТАЦИИ")
            else set()
        )
        if (
            title_models == {"238"}
            or table_models == {"238"}
            or _YAMZ_VARIANT_SCOPE.match(" ".join(text.split()))
        ):
            return tuple(engine for engine in engines if "ЯМЗ-238" in engine)
    return engines


def variant_note(chunk: ChunkRecord, engine: str) -> str | None:
    """Даёт условие выбора внутри фрагмента, общего для нескольких вариантов."""
    flags = chunk["variant_flags"]
    text = " ".join(chunk["text"].casefold().split())
    if engine == "ЯМЗ-236М2":
        if (
            "для шестицилиндровых двигателей" in text
            and "для восьмицилиндровых двигателей" in text
        ):
            return (
                "ЯМЗ-236М2 — шестицилиндровый. Используй порядок для шести цилиндров."
            )
        if "mentions_238" in flags or "mentions_v8" in flags:
            return (
                "Для ЯМЗ-236М2 используй общие сведения и нормы для ЯМЗ-236М2. "
                "Значения и операции для ЯМЗ-238 и V8 относятся к другим двигателям."
            )
    if "partial_40905" in flags and engine == "ЗМЗ-40905.10":
        return (
            "Датчик аварийного давления масла из этого фрагмента установлен "
            "только на части двигателей ЗМЗ-40905.10. Уточни комплектацию машины."
        )
    if any(flag.startswith("conditional_") for flag in flags):
        return f"К двигателю {engine} применяй только общие операции и оговорки для его модели."
    return None


@dataclass(frozen=True, slots=True)
class Block:
    text: str
    page: int
    table_header: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class TableStart:
    line: int
    header: tuple[str, ...] = ()
    number: str | None = None
    continued: bool = False
    title: str | None = None


def _heading(line: str, doc_id: str) -> str | None:
    if len(line) > _MAX_TITLE_CHARACTERS or _TOC_ENTRY.search(line):
        return None
    if inline := _INLINE_HEADING.match(line):
        return inline[1]
    if (
        _NAMED_HEADING.match(line)
        or _NUMBERED_HEADING.match(line)
        or (doc_id == "yamz236_rk" and _MAIN_HEADING.match(line))
        or _uppercase_title(line)
    ):
        return line
    return None


def _uppercase_title(line: str) -> bool:
    return (
        len(line) <= _MAX_TITLE_CHARACTERS
        and line.isupper()
        and 2 <= len(line.split()) <= 14
        and not line.endswith((".", "!", ":", ";"))
        and not line.startswith(("ГОСТ", "ТУ ", "ВНИМАНИЕ", "АО «", "ОАО «"))
        and line[0].isalpha()
    )


def _prose(
    lines: Sequence[str], page: int, doc_id: str, *, in_module: bool
) -> Iterator[Block | str]:
    paragraph: list[str] = []
    in_point = False
    pos = 0
    while pos < len(lines):
        line = lines[pos]
        pos += 1
        title = None if not line or in_module else _heading(line, doc_id)
        if title and title == line and _uppercase_title(line):
            while pos < len(lines) and _uppercase_title(lines[pos]):
                line += "\n" + lines[pos]
                pos += 1
            title = " ".join(line.split())
        starts_point = bool(_POINT_START.match(line))
        if paragraph and (
            not line
            or title
            or starts_point
            or _PARAGRAPH_START.match(line)
            or (
                not in_point
                and line[0].isupper()
                and _SENTENCE_END.search(paragraph[-1])
            )
        ):
            yield Block("\n".join(paragraph), page)
            paragraph = []
            in_point = False
        if title:
            yield title
        if line:
            paragraph.append(line)
            in_point |= starts_point
    if paragraph:
        yield Block("\n".join(paragraph), page)


def _column_header(lines: Sequence[str], index: int, doc_id: str) -> tuple[str, ...]:
    candidate = "\n".join(lines[index : index + 22])
    for pattern in _TABLE_COLUMNS:
        if match := pattern.match(candidate):
            return tuple(match[0].splitlines())
    if doc_id == "yamz236_rk" and _DEFECT_TABLE_START.match(candidate):
        return _DEFECT_TABLE_HEADER
    return ()


def _table_starts(lines: Sequence[str], doc_id: str) -> Iterator[TableStart]:
    skip_until = 0
    found = False
    for index, line in enumerate(lines):
        if index < skip_until:
            continue
        if label := _TABLE_LABEL.match(line):
            continued = bool(label["continued"]) or "(продолжение)" in line.lower()
            offsets = takewhile(
                lambda offset: not _TABLE_LABEL.match(lines[offset]),
                range(index + 1, min(index + 8, len(lines))),
            )
            column_index, header = next(
                (
                    (offset, header)
                    for offset in offsets
                    if (header := _column_header(lines, offset, doc_id))
                ),
                (index + 1, ()),
            )
            caption = lines[index + 1 : column_index]
            title = None
            if caption and _heading(caption[0], doc_id):
                title = " ".join(caption)
            start = index
            if found and index > skip_until and _NAMED_HEADING.match(lines[index - 1]):
                start -= 1
                if start > skip_until and _NAMED_HEADING.match(lines[start - 1]):
                    start -= 1
                title = " ".join(lines[start:index])
            if not header and not continued and column_index < len(lines):
                first = lines[column_index]
                if (
                    first
                    and len(first) <= _MAX_TITLE_CHARACTERS
                    and not (_TABLE_LABEL.match(first) or first[0].isdigit())
                ):
                    header = (first,)
                    if column_index + 1 < len(lines) and _TABLE_UNIT.fullmatch(
                        lines[column_index + 1]
                    ):
                        header += (lines[column_index + 1],)
            yield TableStart(
                line=start,
                header=header,
                number=label["number"].casefold(),
                continued=continued,
                title=title,
            )
            found, skip_until = True, column_index + len(header)
        elif not found and (header := _column_header(lines, index, doc_id)):
            yield TableStart(line=index, header=header)
            found, skip_until = True, index + len(header)


def _blocks(pages: Sequence[PageRecord], *, in_module: bool) -> Iterator[Block | str]:
    previous_page = 0
    previous_table = None
    fixed_end = 0
    fixed_header: tuple[str, ...] = ()
    for page in pages:
        doc_id, number = page["doc_id"], page["pdf_page"]
        lines = page["text_clean"].strip().splitlines()
        if previous_page + 1 != number:
            previous_table = None
        previous_page = number
        tables = list(_table_starts(lines, doc_id))
        if fixed_table := _TORQUE_TABLES.get((doc_id, number)):
            fixed_end, title = fixed_table
            fixed_header = next((item.header for item in tables if item.header), ())
            yield title
        if number <= fixed_end:
            yield Block("\n".join(lines), number, fixed_header)
            previous_table = None
            continue

        if previous_table and (not tables or tables[0].line > 0):
            header = previous_table.header
            if (header and tuple(lines[: len(header)]) == header) or _TABLE_NOTE.match(
                lines[0]
            ):
                tables.insert(0, TableStart(0, header, previous_table.number, True))

        prose_end = tables[0].line if tables else len(lines)
        yield from _prose(lines[:prose_end], number, doc_id, in_module=in_module)
        active_table = previous_table
        for table, end in zip(
            tables, [item.line for item in tables[1:]] + [len(lines)]
        ):
            if table.title and not in_module:
                yield table.title
            header = table.header
            number_label = table.number
            if active_table and (
                (table.continued and table.number == active_table.number)
                or (table.number is None and header and header == active_table.header)
            ):
                header = active_table.header or header
                number_label = active_table.number
            yield Block("\n".join(lines[table.line : end]), number, header)
            active_table = TableStart(table.line, header, number_label)
        previous_table = active_table if tables else None


def _module_title(pages: Sequence[PageRecord]) -> str:
    lines = pages[0]["text_clean"].strip().splitlines()
    # На первой странице модулей часто дважды напечатан один и тот же заголовок.
    for index in range(1, min(4, len(lines))):
        if lines[:index] == lines[index : 2 * index]:
            title = " ".join(lines[:index])
            if len(title) <= _MAX_TITLE_CHARACTERS:
                return title
    return lines[0] if lines and len(lines[0]) <= _MAX_TITLE_CHARACTERS else _INTRO


def _sections(
    pages: Sequence[PageRecord], module_code: str | None
) -> Iterator[tuple[str, list[Block]]]:
    title = _module_title(pages) if module_code else _INTRO
    blocks: list[Block] = []
    for item in _blocks(pages, in_module=module_code is not None):
        if isinstance(item, str):
            if blocks:
                yield title, blocks
            title, blocks = item, []
        else:
            blocks.append(item)
    if blocks:
        yield title, blocks


def _zmz_scope(text: str) -> list[str]:
    return sorted(
        {
            f"{'conditional' if match['condition'] else 'only'}_{match['model']}"
            for match in _ZMZ_VARIANT_SCOPE.finditer(" ".join(text.split()))
        }
    )


def _variant_flags(doc_id: str, title: str, text: str) -> list[str]:
    flags: list[str] = []
    if doc_id == "yamz236_re":
        context = f"{title}\n{text}"
        if _MENTIONS_238.search(context):
            flags.append("mentions_238")
        if _MENTIONS_V8.search(context):
            flags.append("mentions_v8")
    if doc_id == "zmz409_rk":
        flags.extend(_zmz_scope(text))
        if _PARTIAL_40905.search(" ".join(text.split())):
            flags.append("partial_40905")
    return flags


def _split_block(text: str, limit: int) -> Iterator[str]:
    if len(text) <= limit:
        yield text
        return
    rows: list[str] = []
    size = 0
    for line in text.splitlines():
        if rows and size + 1 + len(line) > limit:
            yield "\n".join(rows)
            rows, size = [], 0
        # Отдельная слишком длинная строка делится по пробелам, если они есть.
        while len(line) > limit:
            cut = line.rfind(" ", 0, limit + 1)
            cut = cut if cut > 0 else limit
            yield line[:cut]
            line = line[cut:].lstrip()
        if line or rows:
            size += len(line) + bool(rows)
            rows.append(line)
    if rows:
        yield "\n".join(rows)


def _pack_prose(blocks: Iterable[Block], doc_id: str, limit: int) -> Iterator[str]:
    window: list[str] = []
    size = 0
    target = min(_TARGET_CHARACTERS, limit)
    for block in blocks:
        length = len(block.text)
        scoped = (
            doc_id == "zmz409_rk"
            and any(flag.startswith("only_") for flag in _zmz_scope(block.text))
        ) or (
            doc_id == "yamz236_re"
            and _YAMZ_VARIANT_SCOPE.match(" ".join(block.text.split()))
        )
        if scoped or length > target:
            if window:
                yield "\n".join(window)
            yield from _split_block(block.text, limit)
            window, size = [], 0
            continue
        if window and size + 1 + length > target:
            yield "\n".join(window)
            last = window[-1]
            # Повторяем целый абзац, если после перекрытия помещается новый текст.
            window = [last] if len(last) + 1 + length <= target else []
            size = len(last) if window else 0
        size += length + bool(window)
        window.append(block.text)
    if window:
        yield "\n".join(window)


def chunk_pages(
    pages: Iterable[PageRecord],
    *,
    doc_id: str,
    engines: Sequence[str],
    designation: str,
    page_count: int,
) -> Iterator[ChunkRecord]:
    """Строит чанки одного документа в порядке страниц PDF."""
    source = sorted(pages, key=lambda page: page["pdf_page"])
    seen: set[int] = set()
    for page in source:
        number = page["pdf_page"]
        if page["doc_id"] != doc_id or not 1 <= number <= page_count:
            raise ValueError(f"{doc_id}: недопустимая страница PDF {number}")
        if number in seen:
            raise ValueError(f"{doc_id}: повтор метаданных страницы PDF {number}")
        seen.add(number)

    occurrences: Counter[int] = Counter()
    for module_code, group in groupby(source, key=lambda page: page["module_code"]):
        content = [page for page in group if page["text_clean"].strip()]
        if not content:
            continue
        for title, blocks in _sections(content, module_code):
            for (number, header), page_blocks in groupby(
                blocks, key=lambda block: (block.page, block.table_header)
            ):
                context = "\n".join((title, *(header or ())))
                prefix = " · ".join((", ".join(engines), designation, context))
                limit = _MAX_CHARACTERS - len(prefix) - 1
                if limit <= 0:
                    raise ValueError(
                        f"{doc_id}: слишком длинный контекст стр. {number}"
                    )
                if header is None:
                    texts = _pack_prose(page_blocks, doc_id, limit)
                else:
                    table_text = "\n".join(block.text for block in page_blocks)
                    texts = _split_block(table_text, limit)
                for text in texts:
                    occurrences[number] += 1
                    yield {
                        "chunk_id": f"{doc_id}:{number:03d}:{occurrences[number]:02d}",
                        "doc_id": doc_id,
                        "engines": list(engines),
                        "pdf_pages": [number, number],
                        "section_title": title,
                        "module_code": module_code,
                        "variant_flags": _variant_flags(doc_id, context, text),
                        "context": context,
                        "text": text,
                        "search_text": f"{prefix}\n{text}",
                    }
