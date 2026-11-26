"""Проверки импортов внутренних слоёв без загрузки модулей приложения."""

import ast
import sys
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

import pytest

SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
IO_MODULES = {
    "asyncio",  # Сетевые операции доступны через корневой модуль.
    "dbm",
    "http",
    "io",
    "os",
    "pathlib",
    "shutil",
    "socket",
    "socketserver",
    "sqlite3",
    "ssl",
    "subprocess",
    "tempfile",
    "urllib",
}
ALLOWED_ROOTS = (sys.stdlib_module_names - IO_MODULES) | {"pydantic"}


def imported_modules(source: str, package: str) -> Iterator[tuple[int, str]]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                yield node.lineno, f"{module}.{alias.name}"


def forbidden_imports(source: str, package: str, layer: str) -> list[tuple[int, str]]:
    allowed_layers = ("mechanic.domain",)
    if layer == "application":
        allowed_layers += ("mechanic.application",)

    return [
        (line, module)
        for line, module in imported_modules(source, package)
        if module.split(".", 1)[0] not in ALLOWED_ROOTS
        and not any(
            module == allowed or module.startswith(f"{allowed}.")
            for allowed in allowed_layers
        )
    ]


@pytest.mark.parametrize("layer", ["domain", "application"])
def test_inner_layer_imports(layer: str) -> None:
    files = sorted((SOURCE_ROOT / "mechanic" / layer).rglob("*.py"))
    assert files, f"Не найдены модули слоя {layer}"

    violations = []
    for path in files:
        package = ".".join(path.parent.relative_to(SOURCE_ROOT).parts)
        for line, module in forbidden_imports(
            path.read_text(encoding="utf-8"), package, layer
        ):
            violations.append(f"{path.relative_to(SOURCE_ROOT)}:{line}: {module}")

    assert not violations, "Запрещённые импорты:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    ("layer", "source", "module"),
    [
        ("domain", "import starlette", "starlette"),
        ("domain", "import sqlite3", "sqlite3"),
        ("domain", "from asyncio import open_connection", "asyncio.open_connection"),
        ("domain", "from .. import application", "mechanic.application"),
        (
            "application",
            "from ..infrastructure import settings",
            "mechanic.infrastructure.settings",
        ),
        ("application", "from socket import socket", "socket.socket"),
    ],
)
def test_forbidden_import_is_reported(layer: str, source: str, module: str) -> None:
    assert forbidden_imports(source, f"mechanic.{layer}", layer) == [(1, module)]


def test_application_can_import_internal_layers_and_pure_libraries() -> None:
    source = (
        "from collections.abc import Sequence\n"
        "from pydantic import BaseModel\n"
        "from .. import domain\n"
        "from mechanic import application\n"
    )
    assert forbidden_imports(source, "mechanic.application", "application") == []
