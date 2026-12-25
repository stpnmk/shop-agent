#!/usr/bin/env bash
# Пока работает чат, оставьте терминал с сервером модели открытым.
set -euo pipefail
if [ "$#" -ne 1 ] || [ ! -r "$1" ] || [ ! -f "$1" ]; then
    echo "Передайте путь к файлу локальной модели GGUF." >&2
    exit 2
fi
exec llama-server -m "$1" --host 127.0.0.1 --port 18555 -c 8192 -np 1 --jinja -a local-shop
