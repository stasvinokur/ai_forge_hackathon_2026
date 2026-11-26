"""Реальные справочники, индекс руководств и диагностические сессии."""

import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter

from mechanic.domain.models import ManualPage, Urgency, Vehicle, VerdictColor
from mechanic.domain.norms import Norm, NormRange, ProcedureCondition
from mechanic.domain.rules.applicability import check_applicability
from mechanic.domain.rules.ticket_policy import recommend_urgency
from mechanic.domain.rules.triage import TriageStatus, assess_triage, assess_verdict
from mechanic.infrastructure.config_files import (
    DEFAULT_CONFIG_DIR,
    load_applicability,
    load_fault_terms,
    load_norms,
    load_triage,
    load_urgency,
)

_ROOT = Path(__file__).resolve().parents[3]
_MOCK_DATA = _ROOT / "mocks" / "data"
_NUMBER = re.compile(r"\d+(?:,\s*\d+)?")


def _rows(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as file:
        for line in file:
            yield json.loads(line)


def _normalize(text: str) -> str:
    return " ".join(text.split())


def _vehicles() -> list[Vehicle]:
    payload = json.loads((_MOCK_DATA / "vehicles.json").read_text(encoding="utf-8"))
    return TypeAdapter(list[Vehicle]).validate_python(payload["vehicles"])


def test_applicability_matrix_and_config_quotes(
    manual_page_records: Path, manual_chunks: Path
) -> None:
    indexed_pages = {
        ManualPage(doc_id=row["doc_id"], page=row["pdf_page"]): _normalize(
            row["text_clean"]
        )
        for row in _rows(manual_page_records)
    }
    covered_pages = {
        (engine, ManualPage(doc_id=row["doc_id"], page=page))
        for row in _rows(manual_chunks)
        for page in range(row["pdf_pages"][0], row["pdf_pages"][1] + 1)
        for engine in row["engines"]
    }
    with (DEFAULT_CONFIG_DIR / "applicability.yaml").open(encoding="utf-8") as file:
        cells = yaml.safe_load(file)

    matrix = load_applicability()
    fault_types = json.loads(
        (_MOCK_DATA / "fault_types.json").read_text(encoding="utf-8")
    )
    codes = {item["code"] for item in fault_types}
    engines = {vehicle.engine_model for vehicle in _vehicles()}
    assert len(engines) == 5 and len(codes) == 14
    assert set(cells) == engines
    assert all(set(row) == codes for row in cells.values())

    for engine, row in cells.items():
        for code, cell in row.items():
            entry = check_applicability(engine, code, matrix)
            if cell["applicable"] == "unknown":
                assert entry is None
                assert cell == {
                    "applicable": "unknown",
                    "reason": "в руководстве не найдено",
                }
                continue
            assert entry is not None and entry.ref is not None
            assert (entry.applicable, entry.reason) == (
                cell["applicable"],
                cell["reason"],
            )
            assert (engine, entry.ref) in covered_pages
            assert _normalize(cell["quote"]) in indexed_pages[entry.ref], (engine, code)

    for norm in load_norms():
        if isinstance(norm, ProcedureCondition):
            assert _normalize(norm.value) in indexed_pages[norm.ref], norm
            continue
        assert (norm.engine, norm.ref) in covered_pages
        assert _normalize(norm.quote) in indexed_pages[norm.ref], norm
        numbers = [
            float("".join(number.replace(",", ".").split()))
            for number in _NUMBER.findall(norm.quote)
        ]
        if isinstance(norm.value, NormRange):
            expected = [norm.value.min]
            if norm.value.max is not None:
                expected.append(norm.value.max)
        else:
            expected = [norm.value.nominal, norm.value.tolerance]
            assert "±" in norm.quote
        assert any(
            numbers[start : start + len(expected)] == expected
            for start in range(len(numbers))
        ), norm

    paz = matrix["ЗМЗ-5234.10"]
    assert (paz["F11"].applicable, paz["F11"].ref) == (
        True,
        ManualPage(doc_id="zmz5234_rk", page=50),
    )
    assert (paz["F13"].applicable, paz["F13"].ref) == (
        True,
        ManualPage(doc_id="zmz5234_rk", page=51),
    )
    for engine in ("ЗМЗ-40904.10", "ЗМЗ-40905.10"):
        assert (matrix[engine]["F09"].applicable, matrix[engine]["F09"].ref) == (
            False,
            ManualPage(doc_id="zmz409_rk", page=64),
        )
        assert not matrix[engine]["F08"].applicable


def test_main_bearing_torque_keeps_both_yamz236_ranges() -> None:
    assert {
        (norm.value.min, norm.value.max, norm.ref.doc_id, norm.ref.page)
        for norm in load_norms()
        if isinstance(norm, Norm)
        and norm.engine == "ЯМЗ-236М2"
        and norm.parameter == "момент затяжки болтов крышек коренных подшипников"
        and norm.unit == "Н·м"
        and isinstance(norm.value, NormRange)
    } == {
        (421, 461, "yamz236_rk", 56),
        (421, 461, "yamz236_rk", 248),
        (430, 470, "yamz236_rk", 286),
        (430, 470, "yamz236_re", 68),
    }


def test_triage_and_inapplicable_sessions_use_yaml() -> None:
    matrix = load_applicability()
    thresholds = load_triage()
    vehicles = _vehicles()
    assert Counter(
        assess_triage(vehicle, matrix, thresholds).status for vehicle in vehicles
    ) == {
        TriageStatus.NORMAL: 25,
        TriageStatus.ATTENTION: 14,
        TriageStatus.QUARANTINE: 11,
    }

    rejected = set()
    for vehicle in vehicles:
        for session in vehicle.sessions:
            code = session.anomaly_type
            if code is None:
                continue
            entry = check_applicability(vehicle.engine_model, code, matrix)
            if entry is None or entry.applicable:
                continue
            rejected.add((vehicle.vehicle_id, session.session_id, code))
            verdict = assess_verdict(vehicle, session, matrix, thresholds)
            assert verdict.color == VerdictColor.YELLOW_PRELIMINARY
            assert entry.reason in verdict.reasons
            assert verdict.references == (entry.ref,)

    assert rejected == {
        ("P854BT78", "S-0021", "F14"),
        ("T801PO178", "S-0046", "F11"),
        ("M260EH47", "S-0079", "F13"),
        ("K354KC98", "S-0087", "F12"),
        ("Y652CK98", "S-0132", "F08"),
        ("C808CM178", "S-0144", "F09"),
        ("C933KX98", "S-0163", "F09"),
    }


def test_fault_terms_and_urgency_cover_all_codes() -> None:
    terms = load_fault_terms()
    rules = load_urgency()
    codes = {f"F{number:02d}" for number in range(1, 15)}
    assert set(terms) == set(rules.base) == codes
    assert "гидротолкатель" in terms["F01"].by_engine["ЗМЗ-40905.10"]
    by_urgency = {
        urgency: {
            code for code in codes if recommend_urgency(code, rules).urgency == urgency
        }
        for urgency in Urgency
    }
    assert by_urgency[Urgency.HIGH] == {"F01", "F02", "F03", "F14"}
    assert by_urgency[Urgency.LOW] == {"F10"}
    assert by_urgency[Urgency.MEDIUM] == codes - {"F01", "F02", "F03", "F10", "F14"}
