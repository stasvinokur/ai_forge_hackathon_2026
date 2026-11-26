#!/bin/sh
set -eu

port=${1:-${TUNNEL_PORT:-8081}}
case "$port" in
    ''|*[!0-9]*|??????*)
        echo "Укажите порт от 1 до 65535." >&2
        exit 2
        ;;
esac
if [ "$port" -lt 1 ] || [ "$port" -gt 65535 ] || [ "$#" -gt 1 ]; then
    echo "Использование: scripts/tunnel.sh [порт от 1 до 65535]" >&2
    exit 2
fi
if ! command -v cloudflared >/dev/null 2>&1; then
    echo "Установите cloudflared для запуска туннеля." >&2
    exit 1
fi

echo "Ссылка Cloudflare будет публичной. Quick Tunnel не поддерживает SSE." >&2
exec cloudflared tunnel --url "http://localhost:$port"
