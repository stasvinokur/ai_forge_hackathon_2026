"""Точка сборки и запуска бэкенда."""

from mechanic.presentation.api.app import create_app

app = create_app()
