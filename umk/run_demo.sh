#!/usr/bin/env bash
# Поднимает демо «УМК» с нуля: venv -> зависимости -> миграции -> демо-данные -> сервер :8000
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt requests
# Кириллические шрифты для PDF-экспорта ФОС (если их нет в образе)
if [ ! -f core/assets/fonts/DejaVuSans.ttf ]; then
  mkdir -p core/assets/fonts
  for f in DejaVuSans.ttf DejaVuSans-Bold.ttf; do
    [ -f /usr/share/fonts/truetype/dejavu/$f ] && cp /usr/share/fonts/truetype/dejavu/$f core/assets/fonts/ || true
  done
fi
.venv/bin/python manage.py migrate --no-input
.venv/bin/python manage.py seed_demo
# Привязка по умолчанию — только localhost (безопасно).
# Для доступа из локальной сети: UMK_HOST=0.0.0.0 bash run_demo.sh
exec .venv/bin/python manage.py runserver "${UMK_HOST:-127.0.0.1}:8000" --noreload
