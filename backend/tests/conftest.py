import json
from pathlib import Path

import pytest

from mechanic.infrastructure.config_files import DEFAULT_CONFIG_DIR
from mechanic.infrastructure.manual_pages import IndexedManualPages
from mechanic.infrastructure.rag.chunking import ChunkRecord
from mechanic.infrastructure.rag.embeddings import EMBEDDING_IDS_FILE, EMBEDDINGS_FILE
from mechanic.infrastructure.settings import EnvironmentSettings

_MISSING_INDEX = "Индекс руководств не в git: выполните make manuals && make index"
_MISSING_MATERIALS = "Данные заглушек вне Git. Загрузите материалы: make materials"
_MOCK_DATA = Path(__file__).resolve().parents[2] / "mocks" / "data"


@pytest.fixture(scope="session")
def vehicles_data_path() -> Path:
    path = _MOCK_DATA / "vehicles.json"
    if not path.is_file():
        pytest.skip(_MISSING_MATERIALS)
    return path


@pytest.fixture(scope="session")
def fault_types_data_path() -> Path:
    path = _MOCK_DATA / "fault_types.json"
    if not path.is_file():
        pytest.skip(_MISSING_MATERIALS)
    return path


@pytest.fixture(scope="session")
def synthetic_fleet_path() -> Path:
    return Path(__file__).with_name("fixtures") / "mechanic_fleet.json"


@pytest.fixture(scope="session")
def manual_chunks() -> Path:
    path = EnvironmentSettings().index_dir / "chunks.jsonl"
    if not path.is_file():
        pytest.skip(_MISSING_INDEX)
    return path


@pytest.fixture(scope="session")
def manual_page_records() -> Path:
    path = EnvironmentSettings().index_dir / "pages.jsonl"
    if not path.is_file():
        pytest.skip(_MISSING_INDEX)
    return path


@pytest.fixture(scope="session")
def vector_index_dir(manual_chunks: Path) -> Path:
    index_dir = manual_chunks.parent
    if not all((index_dir / name).is_file() for name in (EMBEDDINGS_FILE, EMBEDDING_IDS_FILE)):
        pytest.skip(_MISSING_INDEX)
    return index_dir


@pytest.fixture(scope="session")
def real_manual_pages(manual_chunks: Path) -> IndexedManualPages:
    return IndexedManualPages(manual_chunks, DEFAULT_CONFIG_DIR / "manuals.yaml")


@pytest.fixture(scope="session")
def synthetic_index_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    index_dir = tmp_path_factory.mktemp("manual-index")
    chunk: ChunkRecord = {
        "chunk_id": "yamz236_re:019:02",
        "doc_id": "yamz236_re",
        "engines": ["ЯМЗ-236М2"],
        "pdf_pages": [19, 19],
        "section_title": "Проверка",
        "module_code": None,
        "variant_flags": [],
        "context": "Проверка",
        "text": "Контрольное описание вымышленной проверки.",
        "search_text": "Контрольное описание вымышленной проверки.",
    }
    (index_dir / "chunks.jsonl").write_text(
        json.dumps(chunk, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return index_dir


@pytest.fixture(scope="session")
def synthetic_manual_pages(synthetic_index_dir: Path) -> IndexedManualPages:
    return IndexedManualPages(
        synthetic_index_dir / "chunks.jsonl", DEFAULT_CONFIG_DIR / "manuals.yaml"
    )
