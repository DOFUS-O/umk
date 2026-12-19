#!/usr/bin/env bash
# UMK demo launcher (Linux/macOS). Ставит окружение, демо-данные и поднимает сервер.
# Использование:  bash run_demo.sh  [--port 8080] [--reset] [--smoke]
set -e
cd "$(dirname "$0")"
PY="$(command -v python3 || command -v python)"
[ -n "$PY" ] || { echo "Нужен Python 3.10+: https://www.python.org/downloads/"; exit 1; }
exec "$PY" installer.py "$@"
