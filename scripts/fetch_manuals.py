"""Подготовка проверенных PDF из реестра руководств."""

import hashlib
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypedDict

import httpx
import pymupdf
import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "config" / "manuals.yaml"
LOCAL_DIR = ROOT / "docs" / "007_хакатон_ИИ"
OUTPUT_DIR = ROOT / "data" / "manuals"
YANDEX_PUBLIC_URL = "https://disk.yandex.ru/d/QdAA8p4m0ySe8Q"
YANDEX_DOWNLOAD_API = "https://cloud-api.yandex.net/v1/disk/public/resources/download"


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


def pdf_problem(path: Path, manual: Manual) -> str | None:
    with path.open("rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    if checksum != manual["sha256"]:
        return "SHA-256 файла отличается от реестра"

    try:
        with pymupdf.open(path) as pdf:
            if pdf.page_count != manual["pages"]:
                return f"ожидалось {manual['pages']} стр., найдено {pdf.page_count}"
    except pymupdf.FileDataError:
        return "не удалось открыть PDF"
    return None


def download_pdf(filename: str, target: Path) -> None:
    with httpx.Client(follow_redirects=True, timeout=60) as client:
        response = client.get(
            YANDEX_DOWNLOAD_API,
            params={"public_key": YANDEX_PUBLIC_URL, "path": f"/{filename}"},
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError:
            raise ValueError("Яндекс Диск вернул некорректный ответ") from None
        href = payload.get("href") if isinstance(payload, dict) else None
        if not isinstance(href, str) or not href.startswith("https://"):
            raise ValueError("Яндекс Диск не вернул ссылку для скачивания")

        with client.stream("GET", href) as response:
            response.raise_for_status()
            with target.open("wb") as file:
                for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                    file.write(chunk)


def prepare_pdf(manual: Manual) -> str:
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
            download_pdf(manual["filename"], candidate)
            origin = "Яндекс Диска"

        if problem := pdf_problem(candidate, manual):
            raise ValueError(f"файл из {origin} не прошёл проверку: {problem}")
        candidate.replace(target)
    return f"файл получен из {origin} и проверен"


def main() -> int:
    context = "подготовка каталога руководств"
    try:
        manuals = load_manuals()
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        for manual in manuals:
            context = manual["doc_id"]
            print(f"OK   {context} — {prepare_pdf(manual)}")
    except httpx.HTTPStatusError as error:
        reason = f"Яндекс Диск вернул HTTP {error.response.status_code}"
    except (httpx.RequestError, httpx.InvalidURL):
        reason = "не удалось скачать файл с Яндекс Диска"
    except (KeyError, TypeError, yaml.YAMLError):
        reason = "некорректный формат реестра руководств"
    except OSError:
        reason = "не удалось прочитать или записать файл"
    except ValueError as error:
        reason = str(error)
    else:
        return 0

    print(f"Ошибка ({context}): {reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
