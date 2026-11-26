import re
from pathlib import Path

import yaml

REGISTRY = Path(__file__).resolve().parents[2] / "config" / "manuals.yaml"


def test_manuals_registry() -> None:
    with REGISTRY.open(encoding="utf-8") as file:
        manuals = yaml.safe_load(file)["manuals"]

    assert len(manuals) == 6
    assert {manual["doc_id"] for manual in manuals} == {
        "yamz236_re",
        "yamz236_rk",
        "yamz536_re",
        "yamz536_rk",
        "zmz5234_rk",
        "zmz409_rk",
    }
    for manual in manuals:
        assert isinstance(manual["designation"], str) and manual["designation"].strip()
        engines = manual["engines"]
        assert isinstance(engines, list) and engines
        assert all(isinstance(engine, str) and engine.strip() for engine in engines)
        assert type(manual["pages"]) is int and manual["pages"] > 0
        assert re.fullmatch(r"[0-9a-f]{64}", manual["sha256"])
