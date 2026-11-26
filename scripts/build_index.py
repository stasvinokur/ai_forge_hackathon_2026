"""Построение индекса руководств."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from fetch_manuals import OUTPUT_DIR as MANUALS_DIR
from fetch_manuals import ROOT, load_manuals

from mechanic.infrastructure.rag.pdf_pages import extract_pdf_pages

PAGES_INDEX = ROOT / "data" / "index" / "pages.jsonl"


def main() -> int:
    if sys.argv[1:] != ["pages"]:
        print("Использование: python scripts/build_index.py pages", file=sys.stderr)
        return 2

    context = "подготовка индекса страниц"
    total = 0
    try:
        manuals = load_manuals()
        PAGES_INDEX.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=PAGES_INDEX.parent) as directory:
            candidate = Path(directory) / PAGES_INDEX.name
            with candidate.open("w", encoding="utf-8", newline="\n") as file:
                for manual in manuals:
                    context = manual["doc_id"]
                    pages = extract_pdf_pages(
                        MANUALS_DIR / f"{context}.pdf", context, manual["pages"]
                    )
                    for page in pages:
                        file.write(json.dumps(page, ensure_ascii=False) + "\n")
                    total += len(pages)
                    print(f"OK   {context} — {len(pages)} стр.")
            context = "запись индекса страниц"
            candidate.replace(PAGES_INDEX)
    except KeyError, TypeError, yaml.YAMLError:
        reason = "некорректный формат реестра руководств"
    except FileNotFoundError:
        reason = "файл не найден, проверьте наличие руководств через make manuals"
    except OSError:
        reason = "не удалось прочитать или записать файл"
    except ValueError as error:
        reason = str(error)
    else:
        print(f"Всего {total} стр. в {PAGES_INDEX.relative_to(ROOT)}")
        return 0

    print(f"Ошибка ({context}): {reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
