import csv
import gzip
import hashlib
import io
import json
import zipfile
from pathlib import Path
from runpy import run_path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_price_index.py"
INDEX_NAME = "eis_auto_parts.jsonl.gz"
CSV_HEADER = [
    "Реестровый номер контракта",
    "Строка контракта",
    "Карточка ЕИС",
    "Дата заключения",
    "Исполнение",
    "Документ исполнения опубликован",
    "Код региона",
    "Регион",
    "ИНН заказчика",
    "Заказчик",
    "Цена контракта, ₽",
    "Код КТРУ",
    "Код ОКПД2",
    "Наименование позиции",
    "Код ОКЕИ",
    "Единица",
    "Количество",
    "Количество не определено",
    "Цена за единицу, ₽",
    "Сумма по позиции, ₽",
    "НДС",
]


def position(
    contract_no: str, name: str, okpd2: str = "29.32.30.390", **values: str
) -> dict[str, str]:
    return {
        "Реестровый номер контракта": contract_no,
        "Строка контракта": "1.1",
        "Карточка ЕИС": f"https://zakupki.gov.ru/?reestrNumber={contract_no}",
        "Дата заключения": "03.05.2026",
        "Исполнение": "исполнение завершено",
        "Документ исполнения опубликован": "14.09.2026 15:57",
        "Код региона": "01",
        "Регион": "Тестовый регион",
        "ИНН заказчика": "0123456789",
        "Заказчик": "Тестовый заказчик",
        "Цена контракта, ₽": "12251,10",
        "Код КТРУ": "29.32.30.390-00000001",
        "Код ОКПД2": okpd2,
        "Наименование позиции": name,
        "Код ОКЕИ": "006",
        "Единица": "шт.",
        "Количество": "2,5",
        "Цена за единицу, ₽": "1225,11",
        "НДС": "НДС 22 %",
        **values,
    }


def write_csv(
    archive: zipfile.ZipFile, filename: str, rows: list[dict[str, str]]
) -> None:
    content = io.StringIO(newline="")
    writer = csv.DictWriter(content, fieldnames=CSV_HEADER, delimiter=";")
    writer.writeheader()
    writer.writerows(rows)
    archive.writestr(filename, content.getvalue().encode("utf-8-sig"))


@pytest.fixture
def source_files(tmp_path: Path) -> tuple[Path, Path, Path]:
    archive = tmp_path / "Контракты_тест.zip"
    chunks = tmp_path / "chunks.jsonl"
    manuals = tmp_path / "manuals.yaml"
    chunks.write_text(
        json.dumps(
            {
                "text": (
                    "Руководство 236-3902150-Б РЭ\n"
                    "Детали 236 ‑ 1234567-а2, 236-1234567-Г2, 409.7654321"
                ),
                "search_text": "Служебное поле 777-9999999",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    manuals.write_text(
        'manuals:\n  - doc_id: test_re\n    designation: "236-3902150-Б РЭ" # тест\n',
        encoding="utf-8",
    )
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as export:
        export.writestr("README.txt", "Тестовое описание источника".encode())
        write_csv(
            export,
            "region_02.csv",
            [
                position("003", "Работа; нормо — час", "45.20.11.000"),
                position(
                    "001",
                    "Фильтр масляный ямз-236",
                    "29.31.10",
                    **{"Строка контракта": "2"},
                ),
                position(
                    "004",
                    "№ 4. «Двигатель ЯМЗ — 238 в сборе»",
                    "00.00",
                    **{"Цена за единицу, ₽": "50000,01"},
                ),
                position("005", "Клапан к ЗМЗ «5234»", "28.13.11"),
                position("006", "Стартер ЗМЗ–40905", "33.17.11"),
                position("007", "Насос водяной ЗМЗ 405", "29.10.11"),
                position("008", "Прокладка ЗМЗ-406", "29.31"),
                position(
                    "009", "Двигатель ЯМЗ-536", **{"Цена за единицу, ₽": "50000,00"}
                ),
                position(
                    "010",
                    "Двигатель неизвестной модели",
                    "29.10.11",
                    **{"Цена за единицу, ₽": "70000"},
                ),
                position("011", "Резистор ЯМЗ", "29.310"),
                position("012", "Резистор ЗМЗ", "99.31.99"),
            ],
        )
        write_csv(
            export,
            "region_01.csv",
            [
                position(
                    "001",
                    "Форсунка; 236\u00a0−\u202f1234567 ‒ г2\nв комплекте",
                    **{"Строка контракта": "10"},
                ),
                position(
                    "002",
                    "Ремень 236-1234567",
                    **{
                        "Исполнение": "исполнение прекращено",
                        "Документ исполнения опубликован": "18.09.2026",
                        "Количество": "",
                        "Количество не определено": "да",
                    },
                ),
                position("013", "Руководство 236-3902150-Б"),
                position("014", "Руководство 236-3902150"),
                position("015", "Деталь 236-1234567-А2", "99.00"),
                position("016", "Деталь 777-9999999"),
                position("017", "Деталь 999236-1234567-А2"),
                position("018", "Нормо-час работ", "29.31.10"),
                position("019", "Термостат 409.7654321-03"),
                position("020", "Генератор ЗМЗ-40904", **{"Цена за единицу, ₽": "0,0"}),
                position("021", "Помпа ЯМЗ-236", **{"Цена за единицу, ₽": "-1"}),
                position("022", "Ремень ЯМЗ-238", **{"Цена за единицу, ₽": ""}),
                position("023", "Клапан ЯМЗ-536", **{"Цена за единицу, ₽": "ошибка"}),
                position("024", "Сцепление ЗМЗ-5234", Количество="NaN"),
                position(
                    "025", "Сцепление ЗМЗ-5234", **{"Цена за единицу, ₽": "Infinity"}
                ),
            ],
        )
    return archive, chunks, manuals


def run_builder(source_files: tuple[Path, Path, Path], out: Path) -> None:
    archive, chunks, manuals = source_files
    main = run_path(str(SCRIPT))["main"]
    assert (
        main(
            [
                "--zip",
                str(archive),
                "--chunks",
                str(chunks),
                "--manuals",
                str(manuals),
                "--out",
                str(out),
            ]
        )
        == 0
    )


def test_build_price_index_filters_and_preserves_provenance(
    source_files: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    out = tmp_path / "prices"
    run_builder(source_files, out)
    path = out / INDEX_NAME
    with gzip.open(path, "rt", encoding="utf-8") as file:
        records = [json.loads(line) for line in file]
    assert [(row["contract_no"], row["line"]) for row in records] == [
        ("001", "10"),
        ("001", "2"),
        ("002", "1.1"),
        ("003", "1.1"),
        ("004", "1.1"),
        ("005", "1.1"),
        ("006", "1.1"),
        ("007", "1.1"),
        ("008", "1.1"),
        ("009", "1.1"),
        ("019", "1.1"),
    ]
    assert records[0] == {
        "designation": "236-1234567-Г2",
        "designation_match": "exact",
        "item_kind": "part",
        "category": "форсунка",
        "engine_family": None,
        "name": "Форсунка; 236\u00a0−\u202f1234567 ‒ г2\nв комплекте",
        "okpd2": "29.32.30.390",
        "ktru": "29.32.30.390-00000001",
        "unit": "шт.",
        "okei": "006",
        "unit_price": 1225.11,
        "quantity": 2.5,
        "qty_undefined": False,
        "vat": "НДС 22 %",
        "contract_no": "001",
        "line": "10",
        "eis_url": "https://zakupki.gov.ru/?reestrNumber=001",
        "region_code": "01",
        "region": "Тестовый регион",
        "signed_at": "2026-05-03",
        "execution": "завершено",
        "execution_published_at": "2026-09-14T15:57:00",
    }
    assert records[1]["designation"] is None
    assert records[1]["designation_match"] is None
    assert records[2]["designation"] == "236-1234567-А2"
    assert records[2]["designation_match"] == "base"
    assert records[2]["quantity"] is None
    assert records[2]["qty_undefined"] is True
    assert records[2]["execution"] == "прекращено"
    assert records[2]["execution_published_at"] == "2026-09-18"
    assert records[-1]["designation"] == "409.7654321"
    assert records[-1]["designation_match"] == "base"
    assert [(row["category"], row["engine_family"]) for row in records[1:]] == [
        ("фильтр масляный", "ЯМЗ-236/238"),
        ("ремень", None),
        ("нормо-час", None),
        ("двигатель в сборе", "ЯМЗ-236/238"),
        ("клапан", "ЗМЗ-5234"),
        ("стартер", "ЗМЗ-409"),
        ("насос водяной", "ЗМЗ-409"),
        ("прочее", "ЗМЗ-409"),
        ("прочее", "ЯМЗ-536"),
        ("термостат", None),
    ]
    index = gzip.decompress(path.read_bytes()).decode()
    assert "0123456789" not in index
    assert "Тестовый заказчик" not in index
    assert all(set(row) == set(records[0]) for row in records)

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"] == (
        "ЕИС (zakupki.gov.ru), реестр контрактов 44-ФЗ, выгрузка 22.10.2026; "
        "исполнение завершено или прекращено с 22.04.2026 по 21.10.2026"
    )
    assert manifest["schema_version"] == 2
    assert manifest["rows_scanned"] == 26
    assert manifest["rows_kept"] == 11
    assert manifest["rows_invalid_numbers"] == 3
    assert manifest["rows_without_positive_price"] == 3
    assert (
        manifest["manual_designations"] == manifest["matched_manual_designations"] == 3
    )
    assert manifest["by_category"]["нормо-час"] == 1
    assert records[3]["item_kind"] == "service"
    assert manifest["by_item_kind"] == {"part": 10, "service": 1}
    assert manifest["rows_with_masked_vin"] == 0
    assert manifest["by_engine_family"] == {
        "null": 4,
        "ЯМЗ-236/238": 2,
        "ЯМЗ-536": 1,
        "ЗМЗ-5234": 1,
        "ЗМЗ-409": 3,
    }
    assert manifest["archive_name"] == source_files[0].name
    assert (
        manifest["archive_sha256"]
        == hashlib.sha256(source_files[0].read_bytes()).hexdigest()
    )
    assert manifest["output_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_build_price_index_is_byte_reproducible(
    source_files: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    first = tmp_path / "первый"
    second = tmp_path / "второй"
    run_builder(source_files, first)
    run_builder(source_files, second)
    assert (first / "manifest.json").read_bytes() == (
        second / "manifest.json"
    ).read_bytes()
    compressed = (first / INDEX_NAME).read_bytes()
    assert compressed == (second / INDEX_NAME).read_bytes()
    assert compressed[4:8] == b"\x00" * 4
    assert compressed[3] & 0x08 == 0


def test_build_price_index_groups_brand_positions_by_category(
    source_files: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    archive, chunks, manuals = source_files
    cases = {
        "Масляный фильтр": "фильтр масляный",
        "Масляный насос": "насос масляный",
        "Помпа": "насос водяной",
        "Термостат": "термостат",
        "ТС107-1306100-06М термостат": "термостат",
        "Прокладка головки блока": "прокладка ГБЦ",
        "Форсунка": "форсунка",
        "Турбокомпрессор": "турбокомпрессор",
        "Датчик аварийного давления масла": "датчик давления масла",
        "Ремень": "ремень",
        "Свеча зажигания": "свеча зажигания",
        "Вкладыш": "вкладыши",
        "Поршневые кольца": "кольца поршневые",
        "Топливный насос высокого давления": "ТНВД",
        "Стартер": "стартер",
        "Генератор": "генератор",
        "Клапан": "клапан",
        "Диск сцепления": "сцепление",
        "№ 20. «Компрессор кондиционера»": "компрессор кондиционера",
        "Компрессор для пневмосистемы": "компрессор пневмотормозов",
        "Компрессор воздушный": "компрессор пневмотормозов",
        "Компрессор в сборе МАЗ": "компрессор пневмотормозов",
        "Компрессор без указания назначения": "прочее",
        "Насос ГУР": "насос ГУР",
        "Насос гидроусилителя руля": "насос ГУР",
        "Кронштейн насоса ГУР": "прочее",
        "Шланг компрессора пневмотормозов": "прочее",
        "Натяжитель компрессора МАЗ в сборе": "прочее",
        "Прокладка компрессора кондиционера": "прочее",
        "Шкив генератора": "прочее",
        "Патрубок турбокомпрессора": "прочее",
        "Маховик, двигатель в сборе указан для совместимости": "прочее",
        "Подшипник": "прочее",
    }
    with chunks.open("a", encoding="utf-8") as file:
        file.write(json.dumps({"text": "Подбор: 5336-3509012"}) + "\n")
    with zipfile.ZipFile(archive, "w") as export:
        rows = [
            position(f"{i:03d}", f"{name} ЯМЗ", **{"Цена за единицу, ₽": "75000"})
            for i, name in enumerate(cases, start=1)
        ]
        rows.append(position("999", "5336‑3509012 «Компрессор в сб.»"))
        write_csv(export, "region_01.csv", rows)
    out = tmp_path / "prices"
    run_builder((archive, chunks, manuals), out)
    with gzip.open(out / INDEX_NAME, "rt", encoding="utf-8") as file:
        records = [json.loads(line) for line in file]
    assert [row["category"] for row in records] == [
        *cases.values(),
        "компрессор пневмотормозов",
    ]
    assert all(row["engine_family"] is None for row in records)


def test_build_price_index_distinguishes_services_kits_and_parts(
    source_files: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    archive, chunks, manuals = source_files
    cases = [
        (
            "Оказание услуг по замене прокладки водяного насоса 409.7654321",
            "усл. ед.",
            "service",
        ),
        ("Фильтр масляный ЯМЗ", "усл.ед", "service"),
        ("Ремкомплект компрессора МАЗ ЯМЗ", "условная единица", "service"),
        ("Стоимость услуг по техническому обслуживанию ЯМЗ", "шт.", "service"),
        ("Замена ремкомплекта компрессора ЗМЗ", "шт.", "service"),
        ("Двигатель ЯМЗ-236 в сборе — ремонт", "шт.", "service"),
        ("Диагностика ЗМЗ", "шт.", "service"),
        ("Техническое обслуживание ЯМЗ", "шт.", "service"),
        ("Р/к масляного фильтра 236-1234567-а2", "шт.", "repair_kit"),
        ("Ремкомплект компрессора пневмотормозов ЯМЗ", "шт.", "repair_kit"),
        ("Рем. комплект насоса ГУР ЗМЗ", "компл.", "repair_kit"),
        ("Ремонтный комплект форсунки ЯМЗ", "шт.", "repair_kit"),
        ("Комплект ремонта насоса ЗМЗ", "шт.", "repair_kit"),
        ("Комплект ремонтный двигателя ЯМЗ", "шт.", "repair_kit"),
        ("Прокладка для ремонта компрессора пневмотормозов ЯМЗ", "шт.", "part"),
        ("Генератор ЯМЗ", "нормо‑час", "service"),
        ("Нормо‑час работ ЗМЗ", "ч", "service"),
    ]
    with zipfile.ZipFile(archive, "w") as export:
        write_csv(
            export,
            "region_01.csv",
            [
                position(
                    f"{i:03d}", name, Единица=unit, **{"Цена за единицу, ₽": "75000"}
                )
                for i, (name, unit, _) in enumerate(cases, start=1)
            ],
        )
    out = tmp_path / "prices"
    run_builder((archive, chunks, manuals), out)
    with gzip.open(out / INDEX_NAME, "rt", encoding="utf-8") as file:
        records = [json.loads(line) for line in file]
    assert [row["item_kind"] for row in records] == [kind for _, _, kind in cases]
    assert records[0]["designation"] == "409.7654321"
    assert records[8]["designation"] == "236-1234567-А2"
    assert [row["category"] for row in records] == ["прочее"] * 15 + ["нормо-час"] * 2
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["by_item_kind"] == {"part": 1, "repair_kit": 6, "service": 10}


def test_build_price_index_masks_vehicle_identifiers_in_gzip(
    source_files: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    archive, chunks, manuals = source_files
    vins = (
        "XTA00000000000001",
        "12345678901234567",
        "ZAB00000000000002",
        "XВA00000000000003",
    )
    plates = ("А123ВС77", "а 123 вс 777")
    with zipfile.ZipFile(archive, "w") as export:
        write_csv(
            export,
            "region_01.csv",
            [
                position(
                    "001", f"Фильтр ЯМЗ VIN: {vins[0]}, ВИН № {vins[1]}, {plates[0]}"
                ),
                position(
                    "002", f"Насос ЗМЗ ({vins[2].lower()}), {vins[3]}, {plates[1]}"
                ),
                position("003", "Ремень ЯМЗ ABCDEFGHJKLMNPRST 98765432109876543"),
            ],
        )
    out = tmp_path / "prices"
    run_builder((archive, chunks, manuals), out)
    index = gzip.decompress((out / INDEX_NAME).read_bytes()).decode()
    assert all(value.lower() not in index.lower() for value in (*vins, *plates))
    assert [json.loads(line)["name"] for line in index.splitlines()] == [
        "Фильтр ЯМЗ VIN скрыт, VIN скрыт, госномер скрыт",
        "Насос ЗМЗ (VIN скрыт), VIN скрыт, госномер скрыт",
        "Ремень ЯМЗ ABCDEFGHJKLMNPRST 98765432109876543",
    ]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["rows_with_masked_vin"] == 2
