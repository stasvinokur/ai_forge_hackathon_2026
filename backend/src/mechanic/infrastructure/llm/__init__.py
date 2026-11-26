"""Адаптеры языковой модели."""

from mechanic.infrastructure.llm.ollama import OllamaOpenAICompatLLM
from mechanic.infrastructure.llm.template import TemplateLLM

__all__ = ["OllamaOpenAICompatLLM", "TemplateLLM"]
