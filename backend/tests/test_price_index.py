import gzip
import json
from pathlib import Path
from typing import Any

from mechanic.application.use_cases.delay_costs import DelayCostService
from mechanic.domain.delay_cost import DelayCostRule
from mechanic.domain.rules.applicability import check_applicability
from mechanic.infrastructure.config_files import load_applicability, load_delay_cost
from mechanic.infrastructure.data.price_index import EisPriceIndex


def _index(directory: Path, *rows: dict[str, Any]) -> EisPriceIndex:
    (directory / "manifest.json").write_text(
        '{"source": "ЕИС", "schema_version": 2}', encoding="utf-8"
    )
    with gzip.open(
        directory / "eis_auto_parts.jsonl.gz", "wt", encoding="utf-8"
    ) as file:
        for i, row in enumerate(rows, start=1):
            defaults = {
                "contract_no": f"{i:03d}",
                "line": "1",
                "eis_url": f"https://zakupki.gov.ru/{i}",
                "signed_at": "2026-10-01",
                "unit": "шт.",
                "okei": "796",
                "region": "Санкт-Петербург",
                "designation": None,
                "designation_match": None,
                "engine_family": None,
                "category": "клапан",
                "unit_price": 100,
                "item_kind": "part",
                "execution": "завершено",
            }
            file.write(json.dumps(defaults | row) + "\n")
    return EisPriceIndex(directory)


def test_exact_and_base_article_search(tmp_path: Path) -> None:
    article = "236-1011048-Б"
    index = _index(
        tmp_path,
        {"designation": article, "designation_match": "exact", "unit_price": 120},
        {"designation": "236-1011048", "designation_match": "base"},
        {"designation": "236-1011048-А", "designation_match": "base"},
        {
            "designation": "236-1011048-В",
            "designation_match": "exact",
            "unit_price": 900,
        },
        *(
            {"designation": "236-1307010-Б2", "designation_match": "exact"}
            for _ in range(3)
        ),
        {"designation": "236-1307010", "designation_match": "base", "unit_price": 2000},
    )
    normalized = index.for_designation("236–1011048-б")
    assert normalized.benchmark.status == "converged"
    assert normalized.reference is None
    assert [price.contract_no for price in normalized.benchmark.contracts] == [
        "003",
        "002",
        "001",
    ]
    exact = index.for_designation("236-1307010-Б2")
    assert exact.benchmark.status == "converged"
    assert exact.reference is None
    assert [price.contract_no for price in exact.benchmark.contracts] == [
        "007",
        "006",
        "005",
    ]


def test_reference_prefers_exact_prices_and_falls_back_to_base(tmp_path: Path) -> None:
    part = "236-1011048"
    index = _index(
        tmp_path,
        {"designation": f"{part}-Б", "designation_match": "exact", "unit_price": 1000},
        {"designation": part, "designation_match": "base", "unit_price": 75},
        {"designation": part, "designation_match": "base", "unit_price": 125},
    )
    exact = index.for_designation(f"{part}-Б")
    assert exact.benchmark.status == "not_converged" and exact.benchmark.n == 3
    assert exact.reference is not None
    assert (exact.reference.n, exact.reference.median) == (1, 1000)
    assert [contract.contract_no for contract in exact.reference.contracts] == ["001"]

    base = index.for_designation(f"{part}-В")
    assert base.benchmark.status == "insufficient"
    assert base.reference is not None
    assert (base.reference.n, base.reference.median) == (2, 100)
    assert [contract.contract_no for contract in base.reference.contracts] == [
        "003",
        "002",
    ]

    missing = index.for_designation("123-4567890-А")
    assert missing.benchmark.n == 0 and missing.reference is None


def test_delay_cost_config() -> None:
    rules = load_delay_cost()
    assert {
        code: (rule.failed_node, rule.index_category)
        for code, rule in rules.items()
        if isinstance(rule, DelayCostRule)
    } == {
        "F01": ("двигатель", "двигатель в сборе"),
        "F02": ("двигатель", "двигатель в сборе"),
        "F03": ("двигатель", "двигатель в сборе"),
        "F05": ("генератор", "генератор"),
        "F09": ("турбокомпрессор", "турбокомпрессор"),
        "F14": ("двигатель", "двигатель в сборе"),
    }
    rule = rules["F01"]
    assert isinstance(rule, DelayCostRule) and "клапана" in rule.basis


def test_f10_selects_only_assembly_parts_for_the_engine(tmp_path: Path) -> None:
    rules = load_delay_cost()
    matrix = load_applicability()
    index = _index(
        tmp_path,
        {
            "category": "компрессор пневмотормозов",
            "engine_family": "ЯМЗ-236/238",
            "unit_price": 7000,
        },
        {
            "category": "насос ГУР",
            "engine_family": "ЗМЗ-409",
            "unit_price": 4000,
        },
        *(
            {
                "category": "насос ГУР",
                "engine_family": "ЗМЗ-409",
                "item_kind": kind,
            }
            for kind in ("service", "repair_kit")
        ),
        {"category": "компрессор кондиционера", "engine_family": "ЗМЗ-409"},
        {"category": "компрессор пневмотормозов", "engine_family": None},
        {"category": "компрессор пневмотормозов", "engine_family": "ЗМЗ-5234"},
    )
    service = DelayCostService(rules, index)
    for engine, node, price in (
        ("ЯМЗ-236М2", "компрессор пневмотормозов", 7000),
        ("ЯМЗ-536", "компрессор пневмотормозов", None),
        ("ЗМЗ-40904.10", "насос ГУР", 4000),
        ("ЗМЗ-40905.10", "насос ГУР", 4000),
    ):
        applicability = check_applicability(engine, "F10", matrix)
        assert applicability is not None and applicability.applicable
        ticket = service.for_ticket("F10", engine, 0)
        fleet = service.for_fleet("F10", engine)
        assert ticket is not None and ticket.failed_node == node
        if price is None:
            assert ticket.failure is None and fleet is None
        else:
            assert ticket.failure is not None and fleet is not None
            assert (ticket.failure.median, ticket.failure.n) == (price, 1)
            assert (fleet.failed_node, fleet.failure_median, fleet.n) == (node, price, 1)
    assert check_applicability("ЗМЗ-5234.10", "F10", matrix) is None
    assert service.for_ticket("F10", "ЗМЗ-5234.10", 0) is None


def test_designation_filters_item_kind_and_unit_before_benchmark(tmp_path: Path) -> None:
    article = "406.1307002-10"
    row = {"designation": article, "designation_match": "exact"}
    index = _index(
        tmp_path,
        {**row, "item_kind": "repair_kit", "unit": "компл.", "unit_price": 300},
        *({**row, "item_kind": "service"} for _ in range(3)),
        {**row, "unit": "м"},
        {
            "designation": "406.1307002",
            "designation_match": "base",
            "item_kind": "repair_kit",
            "unit": "компл.",
            "unit_price": 200,
        },
    )
    assert index.available
    part = index.for_designation(article)
    assert part.benchmark.n == 0 and part.reference is None
    kit = index.for_designation(article, include_repair_kits=True)
    assert kit.benchmark.n == 2 and kit.reference is not None
    assert kit.reference.median == 300


def test_labor_rate_uses_only_hour_units_and_one_price_per_contract(
    tmp_path: Path,
) -> None:
    rows = [
        {"unit": unit, "unit_price": price}
        for unit, price in [
            ("ч", 1000),
            (" Час ", 1200),
            ("нормо-час", 1400),
            ("чел.-ч", 2000),
        ]
    ]
    index = _index(
        tmp_path,
        *({"category": "нормо-час", **row} for row in rows),
        {
            "category": "нормо-час",
            "unit": "ч",
            "contract_no": "001",
            "line": "2",
            "unit_price": 2400,
        },
        {
            "category": "нормо-час",
            "unit": "усл. ед.",
            "okei": "876",
            "unit_price": 470_000,
        },
        {"category": "нормо-час", "unit": "шт.", "okei": "796", "unit_price": 47_000},
        {"category": "прочее", "unit": "ч", "okei": "356", "unit_price": 9999},
    )
    rate = index.labor_rate()
    assert (rate.median, rate.n, rate.p25, rate.p75) == (1300, 4, 1150, 1550)


def test_category_search_filters_family_before_benchmark(tmp_path: Path) -> None:
    index = _index(
        tmp_path,
        *({"engine_family": "ЗМЗ-409", "unit_price": 200} for _ in range(3)),
        {"engine_family": "ЗМЗ-5234", "unit_price": 500},
        *(
            {
                "category": "двигатель в сборе",
                "engine_family": "ЯМЗ-236/238",
                "unit_price": 100_000,
            }
            for _ in range(3)
        ),
    )
    assert index.labor_rate().model_dump() == {
        "median": None,
        "n": 0,
        "p25": None,
        "p75": None,
    }
    for engine in ("ЗМЗ-40904.10", "ЗМЗ-40905.10"):
        assert index.for_analogs("клапан", engine).mean == 200
    assert index.for_analogs("клапан", "ЗМЗ-5234.10").n == 1
    assert index.for_analogs("клапан", "ЯМЗ-536").n == 0
    assert index.engine_assembly("ЯМЗ-236М2").mean == 100_000
    assert index.engine_assembly("ЯМЗ-236/238").n == 3


def test_failure_cost_uses_all_distinct_contracts_and_returns_five_newest(
    tmp_path: Path,
) -> None:
    engine = {"category": "двигатель в сборе", "engine_family": "ЯМЗ-236/238"}
    index = _index(
        tmp_path,
        *(
            {**engine, "unit_price": price, "signed_at": f"2026-10-{day:02d}"}
            for day, price in enumerate((90, 100, 110, 120, 130, 10_000), start=1)
        ),
        {
            **engine,
            "contract_no": "006",
            "signed_at": "2026-10-06",
            "line": "2",
            "unit_price": 99_000,
        },
        {**engine, "engine_family": "ЯМЗ-536", "unit_price": 300},
        {**engine, "category": "турбокомпрессор", "unit_price": 50},
        {**engine, "category": "турбокомпрессор", "unit_price": 70},
        {**engine, "engine_family": None, "unit_price": 9999},
    )
    failure = index.failure_cost("двигатель в сборе", "ЯМЗ-236М2")
    assert failure is not None
    assert (failure.median, failure.n, failure.min, failure.max) == (115, 6, 90, 10_000)
    assert failure.method == "медиана цен исполненных контрактов"
    assert failure.reason is None
    assert [entry.contract_no for entry in failure.contracts] == [
        "006",
        "005",
        "004",
        "003",
        "002",
    ]
    assert failure.contracts[0].eis_url == "https://zakupki.gov.ru/6"

    small = index.failure_cost("турбокомпрессор", "ЯМЗ-236М2")
    assert small is not None
    assert (small.median, small.n, small.reason) == (60, 2, "мало данных (2)")
    assert index.failure_cost("турбокомпрессор", "ЯМЗ-536") is None
