"""Сборка индекса цен ЕИС из региональных CSV в архиве."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from io import TextIOWrapper
from pathlib import Path
from tempfile import TemporaryDirectory

from mechanic.infrastructure.settings import EnvironmentSettings

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_GLOB = "Контракты_*.zip"
INDEX_NAME = "eis_auto_parts.jsonl.gz"
SOURCE = (
    "ЕИС (zakupki.gov.ru), реестр контрактов 44-ФЗ, выгрузка 22.10.2026; "
    "исполнение завершено или прекращено с 22.04.2026 по 21.10.2026"
)
SCHEMA_VERSION = 2

CSV_COLUMNS = {
    "name": "Наименование позиции",
    "okpd2": "Код ОКПД2",
    "ktru": "Код КТРУ",
    "unit": "Единица",
    "okei": "Код ОКЕИ",
    "unit_price": "Цена за единицу, ₽",
    "quantity": "Количество",
    "qty_undefined": "Количество не определено",
    "vat": "НДС",
    "contract_no": "Реестровый номер контракта",
    "line": "Строка контракта",
    "eis_url": "Карточка ЕИС",
    "region_code": "Код региона",
    "region": "Регион",
    "signed_at": "Дата заключения",
    "execution": "Исполнение",
    "execution_published_at": "Документ исполнения опубликован",
}

OKPD2_PREFIXES = ("29.31", "29.32", "29.10", "28.13", "33.17", "45.20")
DASH_CHARS = "‐‑‒–—−"
DASHES = str.maketrans(dict.fromkeys(DASH_CHARS, "-"))
ENGINE_PATTERNS = {
    "ЯМЗ-236/238": re.compile(r"ЯМЗ[\s-]*23[68]"),
    "ЯМЗ-536": re.compile(r"ЯМЗ[\s-]*536"),
    "ЗМЗ-5234": re.compile(r"ЗМЗ[\s-]*523|ЗМЗ.{0,6}5234"),
    "ЗМЗ-409": re.compile(r"ЗМЗ[\s-]*(?:409|405|406)"),
}
LABOR_PATTERN = re.compile(r"\bнормо[\s-]*час\w*\b", re.IGNORECASE)
SERVICE_UNIT = re.compile(r"усл(?:овная)?[.\s]*ед(?:иница)?\.?", re.IGNORECASE)
SERVICE_NAME = re.compile(
    r"\b(?:оказание\s+услуг|услуг\w*\s+по|замен[ау]|ремонт|диагностик[ау]|"
    r"техническое\s+обслуживание|работ\w*\s+по\s+(?:замене|ремонту|диагностике))\b",
    re.IGNORECASE,
)
REPAIR_KIT = re.compile(
    r"\b(?:ремкомплект\w*|рем\.\s*комплект\w*|р\s*/\s*к|"
    r"ремонтн\w*\s+комплект\w*|комплект\w*\s+(?:ремонта|ремонтн\w*))\b",
    re.IGNORECASE,
)
NAME_PREFIX = re.compile(
    r"""^[\s"'«»„“”№(]*(?:(?:[А-ЯЁA-Z]{1,4}(?=\d+[.-]\d))?\d+(?:[.-]\d+[А-ЯЁA-Z]?)*"""
    r"""(?:-[А-ЯЁA-Z0-9]{1,3})?[\s"'«»„“”():.;-]+)?""",
    re.IGNORECASE,
)
ENGINE_HEAD = re.compile(r"двигател[ьи]\b", re.IGNORECASE)
COMPRESSOR_HEAD = re.compile(r"компрессоры?\b", re.IGNORECASE)
AIR_CONDITIONING = re.compile(r"\bкондиционер", re.IGNORECASE)
PNEUMATIC = re.compile(r"\b(?:пневм|тормоз|воздушн)", re.IGNORECASE)
COMPRESSOR_ASSEMBLY = re.compile(r"\bв\s+(?:сборе|сб)\b", re.IGNORECASE)
COMPRESSOR_DESIGNATION = re.compile(
    r"\b(?:ямз|маз)(?![а-яё])|(?<!\w)\d{2,4}\s*[.-]\s*35090\d{2}(?!\d)",
    re.IGNORECASE,
)
CATEGORY_PATTERNS = {
    category: re.compile(pattern, re.IGNORECASE)
    for category, pattern in {
        "фильтр масляный": r"фильтр\w*\s+маслян|маслян\w*\s+фильтр",
        "насос масляный": r"насос\w*\s+маслян|маслян\w*\s+насос",
        "насос водяной": r"насос\w*\s+водян|водян\w*\s+насос|\bпомп",
        "термостат": r"термостат\w*",
        "прокладка ГБЦ": r"проклад\w*\s+(?:гбц|головк\w*\s+блок)",
        "форсунка": r"форсунк\w*",
        "турбокомпрессор": r"турбокомпрессоры?\b",
        "датчик давления масла": r"датчик\w*\s+(?:\w+\s+)?давлен\w*\s+масл",
        "ремень": r"\b(?:ремень|ремн)",
        "свеча зажигания": r"свеч\w*\s+зажиган",
        "вкладыши": r"\bвкладыш",
        "кольца поршневые": r"кольц\w*\s+поршнев|поршнев\w*\s+кольц",
        "ТНВД": r"\bтнвд\b|топливн\w*\s+насос\w*\s+высокого\s+давлен",
        "стартер": r"\bстартер",
        "генератор": r"генераторы?\b",
        "насос ГУР": r"насосы?\s+(?:гура?|гидроусилител(?:я|ей))\b",
        "клапан": r"\bклапан",
        "сцепление": r"(?:диск\s+|корзина\s+)?сцеплен",
    }.items()
}

# Пробелы и переносы в руководствах встречаются вокруг разделителей артикула.
PART_PATTERN = re.compile(
    rf"(?<!\w)(?<!\d[.\-{DASH_CHARS}])(?P<base>\d{{2,4}}\s*[.\-{DASH_CHARS}]\s*\d{{6,8}})"
    rf"(?:\s*[\-{DASH_CHARS}]\s*[А-ЯЁA-Z0-9]{{1,3}})?(?![\w\-{DASH_CHARS}]|\.\d)",
    re.IGNORECASE,
)
MANUAL_DESIGNATION = re.compile(r"^[ \t]*(?:-[ \t]+)?designation[ \t]*:[ \t]*(.*)")

# В выгрузке встречаются VIN с кириллическими буквами, похожими на латинские.
VIN_LETTERS = "A-HJ-NPR-ZАВЕКМНРСТУХ"
VIN_CHARS = f"{VIN_LETTERS}0-9"
VIN_PATTERN = re.compile(
    rf"""(?<!\w)(?:
        (?:VIN|ВИН)[\s:№=#.,/\-{DASH_CHARS}"'«»(]*[A-ZА-ЯЁ0-9]{{17}}
        | (?=[{VIN_CHARS}]*[0-9])(?=[{VIN_CHARS}]*[{VIN_LETTERS}])[{VIN_CHARS}]{{17}}
    )(?!\w)""",
    re.IGNORECASE | re.VERBOSE,
)
PLATE_PATTERN = re.compile(
    r"(?<!\w)[АВЕКМНОРСТУХ]\s*[0-9]{3}\s*[АВЕКМНОРСТУХ]{2}\s*[0-9]{2,3}(?!\w)",
    re.IGNORECASE,
)

PriceRecord = dict[str, str | float | bool | None]


def normalize_designation(designation: str) -> str:
    return "".join(designation.upper().translate(DASHES).split())


def classify_item(name: str, unit: str, is_labor: bool) -> str:
    if is_labor or SERVICE_UNIT.fullmatch(unit) or SERVICE_NAME.search(name):
        return "service"
    if REPAIR_KIT.search(name):
        return "repair_kit"
    return "part"


def classify_category(
    name: str, item_kind: str, is_labor: bool, is_assembly: bool
) -> str:
    """Определяет категорию по главному предмету в начале очищенного наименования.

    После удаления кавычек и номера позиции применяются явные шаблоны начала
    строки. Упоминание узла дальше уточняет тип компрессора, но само по себе
    не задаёт категорию. Для услуг и ремкомплектов выделяются только нормо-часы.
    """
    if is_labor:
        return "нормо-час"
    if item_kind != "part":
        return "прочее"
    if is_assembly:
        return "двигатель в сборе"
    head = NAME_PREFIX.sub("", name, count=1)
    if COMPRESSOR_HEAD.match(head):
        if AIR_CONDITIONING.search(head):
            return "компрессор кондиционера"
        if PNEUMATIC.search(head) or (
            COMPRESSOR_DESIGNATION.search(name) and COMPRESSOR_ASSEMBLY.search(head)
        ):
            return "компрессор пневмотормозов"
    return next(
        (label for label, pattern in CATEGORY_PATTERNS.items() if pattern.match(head)),
        "прочее",
    )


def load_designations(chunks: Path, manuals: Path) -> tuple[set[str], dict[str, str]]:
    # В config/manuals.yaml обозначения хранятся в однострочных полях designation.
    excluded_bases = set()
    for line in manuals.read_text(encoding="utf-8-sig").splitlines():
        field = MANUAL_DESIGNATION.match(line)
        if field:
            value = re.split(r"\s+#", field[1], maxsplit=1)[0]
            excluded_bases.update(
                normalize_designation(match["base"])
                for match in PART_PATTERN.finditer(value)
            )

    part_bases = {}
    with chunks.open(encoding="utf-8") as file:
        for line_no, line in enumerate(file, start=1):
            try:
                content = json.loads(line)["text"]
                if not isinstance(content, str):
                    raise TypeError
            except (KeyError, TypeError, json.JSONDecodeError):
                raise ValueError(
                    f"Некорректный текст фрагмента в {chunks.name}, строка {line_no}"
                ) from None
            for match in PART_PATTERN.finditer(content):
                base = normalize_designation(match["base"])
                if base not in excluded_bases:
                    part_bases[normalize_designation(match[0])] = base

    # При нескольких вариантах выбираем артикул без суффикса, затем по алфавиту.
    by_base = {}
    for designation in sorted(part_bases):
        by_base.setdefault(part_bases[designation], designation)
    return set(part_bases), by_base


def match_designation(
    name: str, exact: set[str], by_base: dict[str, str]
) -> tuple[str | None, str | None]:
    fallback = None
    for match in PART_PATTERN.finditer(name):
        designation = normalize_designation(match[0])
        if designation in exact:
            return designation, "exact"
        if fallback is None:
            fallback = by_base.get(normalize_designation(match["base"]))
    return (fallback, "base") if fallback else (None, None)


def parse_number(value: str) -> float | None:
    if not value.strip():
        return None
    number = float(value.replace(",", "."))
    if not math.isfinite(number):
        raise ValueError
    return number


def parse_published_at(value: str) -> str:
    date, *time = value.split()
    if not time:
        return datetime.strptime(date, "%d.%m.%Y").date().isoformat()
    time_format = "%H:%M:%S" if time[0].count(":") == 2 else "%H:%M"
    return datetime.strptime(
        " ".join([date, *time]), f"%d.%m.%Y {time_format}"
    ).isoformat()


def scan_archive(
    archive_path: Path, exact: set[str], by_base: dict[str, str]
) -> tuple[list[PriceRecord], Counter[str]]:
    records: list[PriceRecord] = []
    counts: Counter[str] = Counter(
        rows_scanned=0,
        rows_invalid_numbers=0,
        rows_without_positive_price=0,
        rows_invalid_metadata=0,
        rows_with_masked_vin=0,
    )
    with zipfile.ZipFile(archive_path) as archive:
        csv_names = sorted(
            name for name in archive.namelist() if name.lower().endswith(".csv")
        )
        if not csv_names:
            raise ValueError("В архиве нет CSV-файлов")
        for csv_name in csv_names:
            with (
                archive.open(csv_name) as source,
                TextIOWrapper(source, encoding="utf-8-sig", newline="") as file,
            ):
                records.extend(
                    scan_csv(csv.reader(file, delimiter=";"), exact, by_base, counts)
                )
    return records, counts


def scan_csv(
    reader: Iterator[list[str]],
    exact: set[str],
    by_base: dict[str, str],
    counts: Counter[str],
) -> Iterator[PriceRecord]:
    header = next(reader, [])
    missing = set(CSV_COLUMNS.values()).difference(header)
    if missing:
        raise ValueError(f"В CSV отсутствуют колонки: {', '.join(sorted(missing))}")
    columns = {key: header.index(label) for key, label in CSV_COLUMNS.items()}
    name_column = columns["name"]
    code_column = columns["okpd2"]
    unit_column = columns["unit"]
    price_column = columns["unit_price"]
    quantity_column = columns["quantity"]
    width = len(header)

    for fields in reader:
        counts["rows_scanned"] += 1
        if len(fields) != width:
            counts["rows_invalid_metadata"] += 1
            continue
        try:
            price = parse_number(fields[price_column])
            quantity = parse_number(fields[quantity_column])
        except ValueError:
            counts["rows_invalid_numbers"] += 1
            continue
        if price is None or price <= 0:
            counts["rows_without_positive_price"] += 1
            continue

        name = fields[name_column].strip()
        okpd2 = fields[code_column].strip()
        allowed_code = okpd2[:5] in OKPD2_PREFIXES and okpd2[5:6] in ("", ".")
        if not allowed_code and price <= 50_000:
            continue
        normalized_name = name.translate(DASHES)
        possible_assembly = (
            price > 50_000
            and ENGINE_HEAD.match(NAME_PREFIX.sub("", normalized_name, count=1))
            is not None
        )
        if not (allowed_code or possible_assembly):
            continue

        upper_name = normalized_name.upper()
        has_brand = "ЯМЗ" in upper_name or "ЗМЗ" in upper_name
        engine_family = (
            next(
                (
                    family
                    for family, pattern in ENGINE_PATTERNS.items()
                    if pattern.search(upper_name)
                ),
                None,
            )
            if has_brand
            else None
        )
        is_assembly = possible_assembly and engine_family is not None
        if not (allowed_code or is_assembly):
            continue

        designation, designation_match = match_designation(upper_name, exact, by_base)
        unit = fields[unit_column].strip()
        is_labor = (
            LABOR_PATTERN.search(upper_name) is not None
            or LABOR_PATTERN.fullmatch(unit.translate(DASHES)) is not None
        )
        if not (has_brand or designation or (is_labor and okpd2.startswith("45.20."))):
            continue

        values = {key: fields[index].strip() for key, index in columns.items()}
        execution = values["execution"].lower().removeprefix("исполнение ")
        if execution not in {"завершено", "прекращено"}:
            counts["rows_invalid_metadata"] += 1
            continue
        try:
            signed_at = (
                datetime.strptime(values["signed_at"], "%d.%m.%Y").date().isoformat()
            )
            published_at = parse_published_at(values["execution_published_at"])
        except ValueError:
            counts["rows_invalid_metadata"] += 1
            continue

        item_kind = classify_item(name, unit, is_labor)
        masked_name, vin_matches = VIN_PATTERN.subn("VIN скрыт", name)
        counts["rows_with_masked_vin"] += int(vin_matches > 0)
        yield {
            **values,
            "name": PLATE_PATTERN.sub("госномер скрыт", masked_name),
            "designation": designation,
            "designation_match": designation_match,
            "item_kind": item_kind,
            "category": classify_category(
                normalized_name, item_kind, is_labor, is_assembly
            ),
            "engine_family": engine_family,
            "unit_price": price,
            "quantity": quantity,
            "qty_undefined": values["qty_undefined"].lower() == "да",
            "signed_at": signed_at,
            "execution": execution,
            "execution_published_at": published_at,
        }


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def build_price_index(
    archive: Path, chunks: Path, manuals: Path, out: Path
) -> dict[str, object]:
    archive_hash = sha256(archive)
    exact, by_base = load_designations(chunks, manuals)
    records, counts = scan_archive(archive, exact, by_base)
    records.sort(key=lambda row: (str(row["contract_no"]), str(row["line"])))

    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as directory:
        index_path = Path(directory) / INDEX_NAME
        manifest_path = Path(directory) / "manifest.json"
        with (
            index_path.open("wb") as file,
            gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as compressed,
        ):
            for row in records:
                record = json.dumps(
                    row, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                )
                compressed.write((record + "\n").encode("utf-8"))
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "source": SOURCE,
            "archive_name": archive.name,
            "archive_sha256": archive_hash,
            **counts,
            "rows_kept": len(records),
            "by_category": Counter(str(row["category"]) for row in records),
            "by_item_kind": Counter(str(row["item_kind"]) for row in records),
            "by_engine_family": Counter(
                str(row["engine_family"] or "null") for row in records
            ),
            "manual_designations": len(exact),
            "matched_manual_designations": len(
                {row["designation"] for row in records if row["designation"]}
            ),
            "output_sha256": sha256(index_path),
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        index_path.replace(out / index_path.name)
        manifest_path.replace(out / manifest_path.name)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--zip", type=Path, help="Архив выгрузки ЕИС")
    parser.add_argument(
        "--chunks",
        type=Path,
        help="Индекс фрагментов руководств (по умолчанию INDEX_DIR/chunks.jsonl)",
    )
    parser.add_argument(
        "--manuals",
        type=Path,
        default=ROOT / "config/manuals.yaml",
        help="Список руководств с их обозначениями",
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "data/prices", help="Каталог для индекса цен"
    )
    try:
        args = parser.parse_args(argv)
    except argparse.ArgumentError:
        parser.exit(
            2,
            "Ошибка: неверные параметры запуска. Список параметров доступен через --help.\n",
        )
    archive = args.zip
    if archive is None:
        archives = sorted((ROOT / "docs/zakupki").glob(ARCHIVE_GLOB))
        if len(archives) != 1:
            parser.exit(
                2,
                "Укажите --zip: в docs/zakupki ожидается один архив Контракты_*.zip.\n",
            )
        archive = archives[0]
    try:
        chunks = args.chunks or EnvironmentSettings().index_dir / "chunks.jsonl"
        manifest = build_price_index(archive, chunks, args.manuals, args.out)
    except (csv.Error, zipfile.BadZipFile):
        parser.exit(1, "Ошибка: повреждён ZIP-архив или CSV внутри архива.\n")
    except UnicodeError:
        parser.exit(1, "Ошибка: входной файл содержит некорректный UTF-8.\n")
    except OSError:
        parser.exit(
            1, "Ошибка: не удалось прочитать входные файлы или записать индекс.\n"
        )
    except ValueError as error:
        parser.exit(1, f"Ошибка: {error}\n")
    print(
        f"Просмотрено строк: {manifest['rows_scanned']}. Сохранено: {manifest['rows_kept']}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
