"""Подготовка руководств и поставки заглушек для стенда."""

import argparse
import hashlib
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypedDict
from zipfile import BadZipFile, ZipFile

import httpx
import pymupdf
import yaml

from mechanic.infrastructure.settings import EnvironmentSettings

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "config" / "manuals.yaml"
LOCAL_DIR = ROOT / "docs" / "007_хакатон_ИИ"
OUTPUT_DIR = ROOT / "data" / "manuals"
YANDEX_DOWNLOAD_API = "https://cloud-api.yandex.net/v1/disk/public/resources/download"
MOCKS_DIR = ROOT / "mocks"
MOCK_ARCHIVE_ROOT = "neurodvs_hackathon_mock_2026-11-16"
MOCK_ARCHIVE = f"{MOCK_ARCHIVE_ROOT}.zip"
MOCK_ARCHIVE_SHA256 = "a76b22573a0b7185229827fe148d94c35a93a2b4ec8bc47daedbb3f100490e1e"
# README организаторов остаётся в архиве. В mocks/README.md описан запуск в проекте.
MOCK_FILES = (
    ".env.example",
    "data/fault_types.json",
    "data/vehicles.json",
    "mock_ml/__init__.py",
    "mock_ml/app.py",
    "mock_toir/__init__.py",
    "mock_toir/app.py",
    "openapi_ml.json",
    "openapi_toir.json",
    "requirements.txt",
    "tests/test_mocks.py",
    "tools/export_openapi.py",
)


class MaterialsError(Exception):
    """Ошибка загрузки, которую можно показать без адреса источника."""


class Manual(TypedDict):
    doc_id: str
    filename: str
    designation: str
    engines: list[str]
    pages: int
    sha256: str


def load_manuals() -> list[Manual]:
    with REGISTRY.open(encoding="utf-8") as file:
        return yaml.safe_load(file)["manuals"]


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def pdf_problem(path: Path, manual: Manual) -> str | None:
    if sha256(path) != manual["sha256"]:
        return "SHA-256 файла отличается от реестра"

    try:
        with pymupdf.open(path) as pdf:
            if pdf.page_count != manual["pages"]:
                return f"ожидалось {manual['pages']} стр., найдено {pdf.page_count}"
    except pymupdf.FileDataError:
        return "не удалось открыть PDF"
    return None


def download_material(filename: str, target: Path, public_url: str) -> None:
    if not public_url:
        raise MaterialsError(
            "задайте TASK_MATERIALS_URL (ссылка на материалы задачи из ЛК)"
        )
    with httpx.Client(follow_redirects=True, timeout=60) as client:
        response = client.get(
            YANDEX_DOWNLOAD_API,
            params={"public_key": public_url, "path": f"/{filename}"},
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError:
            raise MaterialsError("Яндекс Диск вернул некорректный ответ") from None
        href = payload.get("href") if isinstance(payload, dict) else None
        if not isinstance(href, str) or not href.startswith("https://"):
            raise MaterialsError("Яндекс Диск не вернул ссылку для скачивания")

        with client.stream("GET", href) as response:
            response.raise_for_status()
            with target.open("wb") as file:
                for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                    file.write(chunk)


def prepare_pdf(manual: Manual, public_url: str) -> str:
    target = OUTPUT_DIR / f"{manual['doc_id']}.pdf"
    if target.is_file() and pdf_problem(target, manual) is None:
        return "файл уже проверен"

    source = LOCAL_DIR / manual["filename"]
    with TemporaryDirectory(dir=OUTPUT_DIR) as directory:
        candidate = Path(directory) / target.name
        if source.is_file():
            shutil.copyfile(source, candidate)
            origin = "локального каталога"
        else:
            download_material(manual["filename"], candidate, public_url)
            origin = "Яндекс Диска"

        if problem := pdf_problem(candidate, manual):
            raise MaterialsError(f"файл из {origin} не прошёл проверку: {problem}")
        candidate.replace(target)
    return f"файл получен из {origin} и проверен"


def prepare_mocks(public_url: str) -> str:
    missing = [name for name in MOCK_FILES if not (MOCKS_DIR / name).is_file()]
    if not missing:
        return "поставка уже на месте"

    with TemporaryDirectory() as directory:
        archive_path = LOCAL_DIR / MOCK_ARCHIVE
        if not archive_path.is_file():
            archive_path = Path(directory) / MOCK_ARCHIVE
            download_material(MOCK_ARCHIVE, archive_path, public_url)
        if sha256(archive_path) != MOCK_ARCHIVE_SHA256:
            raise MaterialsError("SHA-256 архива заглушек отличается от ожидаемого")

        with ZipFile(archive_path) as archive:
            for name in missing:
                target = MOCKS_DIR / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=target.parent) as staging:
                    candidate = Path(staging) / target.name
                    with (
                        archive.open(f"{MOCK_ARCHIVE_ROOT}/{name}") as source,
                        candidate.open("wb") as file,
                    ):
                        shutil.copyfileobj(source, file)
                    candidate.replace(target)
    return f"восстановлено файлов — {len(missing)}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only", choices=("manuals", "mocks"), help="Подготовить только указанную часть."
    )
    args = parser.parse_args()
    secret = EnvironmentSettings().task_materials_url
    public_url = secret.get_secret_value().strip() if secret is not None else ""
    context = "заглушки"
    try:
        if args.only != "manuals":
            print(f"OK   {context} — {prepare_mocks(public_url)}")
        if args.only != "mocks":
            context = "подготовка каталога руководств"
            manuals = load_manuals()
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            for manual in manuals:
                context = manual["doc_id"]
                print(f"OK   {context} — {prepare_pdf(manual, public_url)}")
    except httpx.HTTPStatusError as error:
        reason = f"Яндекс Диск вернул HTTP {error.response.status_code}"
    except (httpx.RequestError, httpx.InvalidURL):
        reason = "не удалось скачать файл с Яндекс Диска"
    except BadZipFile:
        reason = "не удалось прочитать архив заглушек"
    except (KeyError, TypeError, yaml.YAMLError):
        reason = "некорректный формат реестра руководств"
    except OSError:
        reason = "не удалось прочитать или записать файл"
    except MaterialsError as error:
        reason = str(error)
    else:
        return 0

    print(f"Ошибка ({context}): {reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
