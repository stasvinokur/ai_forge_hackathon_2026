from datetime import date, timedelta
from statistics import mean, stdev

import pytest

from mechanic.domain.rules.price_benchmark import (
    PriceObservation,
    price_benchmark,
    price_reference,
)

_DATE = date(2026, 10, 21)


def _price(
    contract: int,
    value: float = 100,
    *,
    age: int = 0,
    unit: str = "шт.",
    line: str = "1",
) -> PriceObservation:
    return PriceObservation(
        contract_no=f"{contract:03d}",
        eis_url=f"https://zakupki.gov.ru/{contract}",
        unit_price=value,
        signed_at=_DATE - timedelta(days=age),
        region="Санкт-Петербург",
        execution="завершено",
        unit=unit,
        line=line,
    )


def test_empty_and_two_contracts_are_insufficient() -> None:
    empty = price_benchmark(())
    assert empty.status == "insufficient"
    assert empty.n == 0 and empty.unit is None and empty.contracts == ()
    assert empty.mean is empty.min is empty.max is empty.v_percent is None
    assert empty.reason == "0 контрактов, нужно не меньше 3"

    two = price_benchmark([_price(1, 90), _price(2, 110)])
    assert two.status == "insufficient" and two.v_percent is None
    assert (two.n, two.mean, two.min, two.max) == (2, 100, 90, 110)
    assert two.reason == "2 контракта, нужно не меньше 3"


def test_reference_median_uses_distinct_contracts_in_the_most_common_unit() -> None:
    reference = price_reference(
        [
            *(_price(5, 10000, unit="компл.", line=str(i)) for i in range(1, 5)),
            _price(4, 500, line="2.162"),
            _price(4, 80, line="2.8"),
            _price(3, 1000),
            _price(2, 90),
            _price(1, 100),
        ]
    )
    assert reference is not None
    assert (reference.unit, reference.n, reference.median) == ("шт.", 4, 95)
    assert (reference.min, reference.max) == (80, 1000)
    assert [row.unit_price for row in reference.contracts] == [80, 1000, 90, 100]


def test_reference_uses_all_comparable_contracts() -> None:
    reference = price_reference(_price(i, float(i)) for i in range(1, 204))
    assert reference is not None
    assert (reference.n, reference.median, reference.min, reference.max) == (
        203,
        102,
        1,
        203,
    )


def test_stops_at_first_three_prices_at_threshold_and_orders_by_date_and_contract() -> (
    None
):
    result = price_benchmark(
        [_price(1, 100), _price(5, 1000, age=2), _price(3, 133), _price(4, 67, age=1)]
    )
    assert result.status == "converged" and result.reason is None
    assert (result.n, result.mean, result.v_percent) == (3, 100, 33)
    assert [row.contract_no for row in result.contracts] == ["003", "001", "004"]


def test_converges_after_adding_next_contract() -> None:
    prices = [70, 100, 140, 100]
    result = price_benchmark(_price(10 - i, value) for i, value in enumerate(prices))
    assert result.n == 4 and result.status == "converged"
    assert result.v_percent == pytest.approx(stdev(prices) / mean(prices) * 100)


def test_counts_distinct_contracts_per_unit_and_uses_first_numeric_line() -> None:
    result = price_benchmark(
        [
            *(_price(4, unit="компл.", line=str(i)) for i in range(1, 8)),
            _price(3, 900, line="10"),
            _price(3, 800, line="2.162"),
            _price(3, 110, line="2.8"),
            _price(3, unit="компл."),
            _price(2, 90),
            _price(1, 100),
        ]
    )
    assert result.unit == "шт." and result.n == 3
    assert [row.unit_price for row in result.contracts] == [110, 90, 100]


def test_only_200_latest_rows_are_eligible() -> None:
    result = price_benchmark(
        [
            *(_price(5, line=str(line)) for line in range(1, 201)),
            _price(4, age=1),
            _price(3, age=2),
            _price(2, age=3),
        ]
    )
    assert result.status == "insufficient" and result.n == 1
    assert result.contracts[0].contract_no == "005"


@pytest.mark.parametrize("count", [4, 21])
def test_variation_above_threshold_when_prices_run_out_or_hit_cap(count: int) -> None:
    prices = [1000, *([100] * (count - 1))]
    result = price_benchmark(_price(count - i, value) for i, value in enumerate(prices))
    expected_n = min(count, 20)
    variation = stdev(prices[:expected_n]) / mean(prices[:expected_n]) * 100
    assert result.status == "not_converged" and result.n == expected_n
    assert result.v_percent == pytest.approx(variation)
    assert result.reason == f"V = {variation:.2f} % — больше 33 %"
    assert len(result.contracts) == expected_n
