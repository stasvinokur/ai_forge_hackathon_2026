#!/bin/sh
set -eu

# Адреса из .env.example работают на хосте. В контейнере Ollama доступен через Docker-мост.
case "${EMBED_BASE_URL:-}" in
    http://localhost:11434|http://127.0.0.1:11434)
        export EMBED_BASE_URL=http://host.docker.internal:11434
        ;;
esac
case "${LLM_BASE_URL:-}" in
    http://localhost:11434/v1|http://127.0.0.1:11434/v1)
        export LLM_BASE_URL=http://host.docker.internal:11434/v1
        ;;
esac

exec "$@"
