from pathlib import Path
from runpy import run_path

import pytest

from mechanic.domain.prices import normalize_designation

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_price_index.py"
normalize_index_designation = run_path(str(SCRIPT))["normalize_designation"]


@pytest.mark.parametrize(
    "source, expected",
    [
        (f" 236\u00a0{dash}\u202f1011048\t{dash}\nб ", "236-1011048-Б")
        for dash in "-‐‑‒–—−"
    ]
    + [("406.\u00a01307049 ‑ a3", "406.1307049-A3"), ("\u00a0\t", "")],
)
def test_script_and_domain_normalize_designations(source: str, expected: str) -> None:
    assert (
        normalize_index_designation(source) == normalize_designation(source) == expected
    )
