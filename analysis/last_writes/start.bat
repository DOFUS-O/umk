@echo off
REM ============================================================
REM  Запуск демо «УМК» на Windows. Python 3.10+ должен быть установлен.
REM  Скачайте его с https://python.org и поставьте с галкой "Add python.exe to PATH".
REM  Файл кладётся РЯДОМ с папкой umk (в корень распакованного архива).
REM  Запуск: двойной клик, либо из консоли: start.bat
REM ============================================================
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if not exist umk\manage.py (
  echo ОШИБКА: рядом с этим файлом нет папки umk\manage.py
  echo Распакуйте архив полностью и запустите start.bat из той же папки.
  pause
  exit /b 1
)

set "PY=python"
%PY% --version >nul 2>&1 || set "PY=py -3"

echo [1/5] Виртуальное окружение...
if not exist umk\.venv\Scripts\python.exe (
  %PY% -m venv umk\.venv || (echo Не удалось создать venv. Проверьте установку Python. & pause & exit /b 1)
)
set "VPY=umk\.venv\Scripts\python.exe"

echo [2/5] Зависимости (Django, openpyxl, python-docx, reportlab)...
"%VPY%" -m pip install --upgrade pip -q
"%VPY%" -m pip install -q -r umk\requirements.txt requests || (echo Не удалось установить пакеты. Проверьте интернет. & pause & exit /b 1)

echo [3/5] Миграции базы данных...
cd umk
"%VPY%" manage.py migrate --no-input || (echo Ошибка миграций. & cd .. & pause & exit /b 1)

echo [4/5] Демо-данные...
"%VPY%" manage.py seed_demo || (echo Ошибка сидинга. & cd .. & pause & exit /b 1)

echo [5/5] Сервер. Откройте в браузере: http://127.0.0.1:8000
echo     Вход: teacher / teacher123
echo     Остановка сервера: Ctrl+C в этом окне
echo.
"%VPY%" manage.py runserver 0.0.0.0:8000 --noreload
cd ..
pause
