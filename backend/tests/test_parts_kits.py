import gzip
import json
import re
from datetime import datetime
from pathlib import Path

import yaml

from mechanic.domain.parts import has_part_number_shape
from mechanic.domain.rules.ticket_policy import supported_spare_parts
from mechanic.infrastructure.config_files import load_parts_kits
from mechanic.infrastructure.manual_pages import IndexedManualPages
from mechanic.infrastructure.rag.chunking import applicable_engines

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
DASHES = str.maketrans(dict.fromkeys("‐‑‒–—−", "-"))
PART_NUMBER = re.compile(r"(\d{2,6}[.-]\d{6,8})(?:-[A-ZА-ЯЁ0-9]{1,4})?")
PART_FIELDS = {"designation", "name", "qty", "doc_id", "pdf_page", "chunk_id", "eis"}
CONDITION_EVIDENCE = {
    "3212.3771000-10": ("3212.3771000-10", "БАТЭ"),
    "6PK 1275": ("без компрессора кондиционера", "40904.1000400-21", "40904.1000400-31"),
    "409060.3707000-10": ("DR17YC", "K6RTC", "АУ14ДВРМ"),
    "406.1006100-10": ("зубчатыми и однорядными втулочными цепями",),
    "20703А3.TVH.P6Q6": ("513.1307082-01", "20703А3.P6Q6"),
    "20803АК3.TVH.P6Q6": ("513.1307122-01", "20803АК3.P6Q6"),
    "2108-1117010-03": ("неразборной конструкции", "2108-1117010-03 или 4021.1117010"),
    "236-1307010-Б2": ("торцовым уплотнением фирмы «КАСО»", "прежней конструкции"),
    "ТС107-06М": ("дренажным клапаном", "Т117-06 или ТС107-06М"),
    "236-1701040-А": ("до изменения",),
    "236Н-1701027-Б": ("до изменения",),
    "2381.1701040": ("после изменения",),
    "2381.1701025": ("после изменения",),
    "ТС 107-1306100-05М": ("дренажным клапаном", "ТС 107-1306100-05М"),
    "5340.1308170-10": ("привода вентилятора и водяного насоса",),
    "5340.3701170-10": ("без компрессора кондиционера",),
    "536.1118010": ("536.1118010", "536.1118010-01"),
}

# В руководстве ЗМЗ указаны только позиции на рисунках для F05 и F11.
# Для F05 ЯМЗ указаны два альтернативных генератора без артикулов деталей ремонта.
PAIRS_WITHOUT_KIT = {
    ("ЗМЗ-5234.10", "F05"),
    ("ЗМЗ-5234.10", "F11"),
    ("ЯМЗ-236М2", "F05"),
}


def _normalize(designation: str) -> str:
    return "".join(designation.translate(DASHES).split()).upper()


def _base(designation: str) -> str:
    normalized = _normalize(designation)
    match = PART_NUMBER.fullmatch(normalized)
    return match[1] if match else normalized


def _contains_designation(text: str, designation: str) -> bool:
    characters = "".join(designation.translate(DASHES).split())
    spaced = r"\s*".join(re.escape(character) for character in characters)
    pattern = rf"(?<!\w)(?<!\w[-./]){spaced}(?!\w|[-./]\w)"
    return re.search(pattern, text.translate(DASHES)) is not None


def test_parts_kits(manual_chunks: Path, vehicles_data_path: Path) -> None:
    registry = yaml.safe_load((CONFIG / "parts_kits.yaml").read_text(encoding="utf-8"))
    assert isinstance(registry, dict) and set(registry) == {"kits"}
    kits = registry["kits"]
    assert isinstance(kits, list) and kits

    applicability = yaml.safe_load(
        (CONFIG / "applicability.yaml").read_text(encoding="utf-8")
    )
    with (CONFIG / "manuals.yaml").open(encoding="utf-8") as file:
        manuals = {
            manual["doc_id"]: manual for manual in yaml.safe_load(file)["manuals"]
        }
    manual_numbers = {
        _base(manual["designation"].removesuffix(" РЭ").removesuffix(" РК"))
        for manual in manuals.values()
    }
    with manual_chunks.open(encoding="utf-8") as file:
        chunks = {chunk["chunk_id"]: chunk for chunk in map(json.loads, file)}
    with gzip.open(
        ROOT / "data/prices/eis_auto_parts.jsonl.gz", "rt", encoding="utf-8"
    ) as file:
        eis_rows = list(map(json.loads, file))
        eis_bases = {
            _base(row["designation"]) for row in eis_rows if row["designation"]
        }
        eis_categories = {row["category"] for row in eis_rows}

    pairs = []
    conditioned = set()
    for kit in kits:
        assert isinstance(kit, dict) and set(kit) == {"engine", "code", "parts"}
        engine, code, parts = kit["engine"], kit["code"], kit["parts"]
        assert isinstance(engine, str) and isinstance(code, str)
        assert applicability[engine][code]["applicable"] is True, (engine, code)
        pairs.append((engine, code))
        assert isinstance(parts, list) and 2 <= len(parts) <= 5, (engine, code)

        designations = set()
        for part in parts:
            assert isinstance(part, dict) and PART_FIELDS <= set(
                part
            ) <= PART_FIELDS | {"category", "condition", "preselect", "repair"}
            for field in ("designation", "name", "doc_id", "chunk_id"):
                assert isinstance(part[field], str) and part[field].strip(), part
            assert type(part["qty"]) is int and part["qty"] > 0, part
            assert type(part["pdf_page"]) is int and part["pdf_page"] > 0, part
            assert type(part["eis"]) is bool, part
            if "category" in part:
                assert part["category"] in eis_categories - {"прочее", "нормо-час"}, (
                    part
                )

            designation = part["designation"]
            normalized = _normalize(designation)
            assert normalized not in designations, (engine, code, designation)
            designations.add(normalized)
            assert _base(designation) not in manual_numbers, part

            chunk = chunks[part["chunk_id"]]
            assert chunk["doc_id"] == part["doc_id"], part
            assert engine in manuals[part["doc_id"]]["engines"], part
            assert engine in applicable_engines(chunk), part
            first_page, last_page = chunk["pdf_pages"]
            assert first_page <= part["pdf_page"] <= last_page, part
            assert _contains_designation(chunk["text"], designation), part
            assert part["eis"] == (_base(designation) in eis_bases), part
            assert type(part.get("preselect", True)) is bool, part
            if not part.get("preselect", True):
                assert part.get("condition"), part
            if condition := part.get("condition"):
                conditioned.add(designation)
                joined_words = re.sub(r"(?<=[а-я])-\n(?=[а-я])", "", chunk["text"].casefold())
                normalized_text = " ".join(joined_words.split())
                for excerpt in CONDITION_EVIDENCE[designation]:
                    assert excerpt.casefold() in normalized_text, part
                    assert excerpt.casefold() in condition.casefold(), part

    assert conditioned == set(CONDITION_EVIDENCE)

    fleet = json.loads(vehicles_data_path.read_text(encoding="utf-8"))
    latest_applicable = set()
    for vehicle in fleet["vehicles"]:
        sessions = vehicle["sessions"]
        if not sessions:
            continue
        latest = max(
            sessions, key=lambda session: datetime.fromisoformat(session["checked_at"])
        )
        engine, code = vehicle["engine_model"], latest["anomaly_type"]
        if (
            latest["status"] == "anomaly"
            and applicability[engine][code]["applicable"] is True
        ):
            latest_applicable.add((engine, code))

    assert PAIRS_WITHOUT_KIT <= latest_applicable
    assert pairs == sorted(latest_applicable - PAIRS_WITHOUT_KIT)


def test_all_kit_parts_have_applicable_evidence_in_the_page_index(
    real_manual_pages: IndexedManualPages,
) -> None:
    pages = real_manual_pages
    kits = load_parts_kits(CONFIG)
    for (engine, _), parts in kits.items():
        for part in parts:
            cited = tuple(
                chunk
                for chunk in pages.read_page(part.doc_id, part.pdf_page, engine)
                if chunk.chunk_id == part.chunk_id
            )
            assert supported_spare_parts((part.designation,), cited, kit=parts) == (
                part.designation,
            )
            if repair := part.repair:
                (source,) = (
                    chunk
                    for chunk in pages.read_page(repair.doc_id, repair.pdf_page, engine)
                    if chunk.chunk_id == repair.chunk_id
                )
                assert source.pdf_pages == (repair.pdf_page,)
                assert " ".join(repair.quote.split()) in " ".join(source.text.split())
            if not has_part_number_shape(part.designation):
                assert not supported_spare_parts((part.designation,), cited)
                assert not supported_spare_parts(
                    (part.designation,), cited, kit=kits["ЯМЗ-236М2", "F02"]
                )
                unrelated_chunk = cited[0].model_copy(update={"chunk_id": "другой"})
                assert not supported_spare_parts(
                    (part.designation,), (unrelated_chunk,), kit=parts
                )
