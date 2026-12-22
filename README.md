# УМК — учебно-методический комплекс (демо MVP)

Django-приложение: дисциплины, версии УМК, компетенции, РПД (DOCX/PDF), тесты и практики,
ФОС с матрицей, справочник норм времени и калькулятор, журнал с экспортом XLSX/CSV,
кабинет студента и приёмочный смоук-тест из 34 проверок.

## Документация

Полная документация проекта — в каталоге [`docs/`](docs/):

| Документ | Что содержит |
|---|---|
| [`docs/README.md`](docs/README.md) | Оглавление и правила ведения документации |
| [`docs/01-analiz-repozitoriya.md`](docs/01-analiz-repozitoriya.md) | Анализ файлов и архитектуры, модель данных, безопасность, соответствие ТЗ |
| [`docs/02-drevo-trebovaniy.md`](docs/02-drevo-trebovaniy.md) | Дерево требований, функциональные и нефункциональные требования, матрица трассировки |
| [`docs/03-polzovatelskaya-dokumentaciya.md`](docs/03-polzovatelskaya-dokumentaciya.md) | Руководство преподавателя, студента и администратора |
| [`docs/04-scenarii-ispolzovaniya.md`](docs/04-scenarii-ispolzovaniya.md) | Сценарии использования UC-01…UC-18 и сквозной демонстрационный сценарий |

---

## 1. Запуск за вас — один клик

**Распакуйте архив полностью** (правой кнопкой → «Извлечь всё» / «Распаковать сюда»).
Запускать двойным кликом **изнутри** открытого архива нельзя — Windows разворачивает
файлы во временную папку, и скрипт ничего не найдёт.

| Ваша система | Что сделать |
|---|---|
| **Windows** | двойной клик по **`start.bat`** |
| **Linux / macOS** | в терминале в папке архива: `bash run_demo.sh` |
| Любая, если скрипт не запустился | `python installer.py` (Windows: `py -3 installer.py`) |

Скрипт сам: создаст виртуальное окружение → поставит зависимости → применит миграции →
наполнит базу демо-данными → поднимет сервер и напишет адрес.

После запуска откройте браузер:

```
http://127.0.0.1:8000
```

**Вход преподавателя:** `teacher` / `teacher123`
**Вход студента:** `student1` / `student123` (есть ещё `student2` / `student123`)
**Админка Django:** `http://127.0.0.1:8000/admin/` (тот же `teacher` / `teacher123`)

Остановить сервер: `Ctrl+C` в окне консоли, либо закрыть окно.

### Единственное предварительное условие

Установленный **Python 3.10 или новее** с галкой **«Add python.exe to PATH»** при установке
(скачать: https://www.python.org/downloads/). Проверить: откройте `cmd` и введите

```
python --version
```

Если пишет «не является внутренней или внешней командой» — поставьте Python и повторите.

Нужен также **доступ в интернет** во время первого запуска: ставятся пакеты Django,
openpyxl, python-docx, reportlab, requests. Дальше интернет не нужен.

---

## 2. Полезные команды

| Команда | Что делает |
|---|---|
| `start.bat` | установить всё и запустить сервер на `:8000` |
| `smoke_test.bat` | поднять сервер на время и прогнать **34 приёмочные проверки** |
| `reset_and_start.bat` | вернуть демо-данные в исходное состояние и запустить сервер |
| `python installer.py --port 8080` | то же самое, но на другом порту |
| `python installer.py --reset` | сбросить данные перед запуском |
| `python installer.py --smoke` | проверка приёмочного сценария |

Вручную (если не хотите полагаться на скрипт):

```bash
cd umk
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt requests      # Windows
.venv/bin/pip install -r requirements.txt requests          # Linux/macOS
.venv/Scripts/python manage.py migrate                      # Windows
.venv/Scripts/python manage.py seed_demo
.venv/Scripts/python manage.py runserver 127.0.0.1:8000 --noreload   # сеть: 0.0.0.0:8000
```

Приёмка (сервер должен работать в другом окне):

```
cd umk && .venv/Scripts/python smoke_test.py --fresh
```

---

## 3. Что внутри архива

```
README.md                 эта инструкция
start.bat                 запуск под Windows (один клик)
smoke_test.bat            34 приёмочные проверки
reset_and_start.bat       сброс демо-данных + запуск
run_demo.sh               запуск под Linux/macOS
installer.py              установщик (его вызывают .bat-файлы, но можно запускать и напрямую)
umk/                      проект (Django 5.2)
  manage.py, requirements.txt, smoke_test.py, README.md, run_demo.sh
  config/                 settings, urls, wsgi
  core/models.py          14 моделей
  core/forms.py           формы
  core/views/             auth / teacher / student / files
  core/services/          grading, norms, imports, exports (DOCX/PDF/XLSX/CSV)
  core/templates/         35 шаблонов (24 teacher / 5 student / 3 auth / 2 partials / base)
  core/static/core/       app.css, app.js
  core/assets/fonts/      DejaVu — кириллица в PDF
  core/migrations/        0001_initial.py
  core/management/commands/seed_demo.py
ТЗ_УМК_MVP.md             техническое задание v1.2 (требования, ACCEPTANCE-сценарий)
docs/                     документация проекта (анализ, требования, руководство, сценарии)
```

`db.sqlite3`, `.venv`, `media/` в архив не вошли — они создаются при первом запуске.
Медиа-файлы (сгенерированные РПД и PDF) появятся в `umk/media/`.

---

## 4. Если что-то не так

| Симптом | Причина и решение |
|---|---|
| `'q' is not recognized as an internal or external command`, битые слова вместо команд | Старая версия `.bat` с кириллицей. В этом архиве `.bat` — чистый ASCII, все тексты вынесены в `installer.py`. Если ошибка осталась — у вас старый файл: распакуйте архив заново. |
| «Python не найден» | Установите Python 3.10+ с галкой *Add python.exe to PATH*, затем перезайдите в Windows (переменная PATH перечитывается при входе). |
| «Порт уже занят» / страница не открывается | `python installer.py --port 8080` |
| `pip install` падает | Нет интернета или корпоративный прокси: `py -3 -m pip install --proxy=http://адрес:порт -r umk/requirements.txt` |
| Windows SmartScreen/антивирус блокирует `.bat` | «Выполнить в любом случае» в свойствах файла, или запускайте `py -3 installer.py` |
| PDF ФОС вместо кириллицы показывает точки | Нет шрифтов в `umk/core/assets/fonts/` — в архиве они есть; проверьте, что распаковка не съела папку. |
| Данные «поехали» после экспериментов | `reset_and_start.bat` |

---

## 5. Демо-данные

После `seed_demo`: 1 преподаватель, 2 студента, 3 дисциплины («Программирование на Python»,
«Базы данных и SQL», «Высшая математика») с версиями УМК, компетенциями, РПД, материалами,
тестами (8 вопросов в варианте), ФОС, журналом и справочником норм (8 записей).
**Коды приглашений** на дисциплины генерируются случайно — смотреть: кабинет преподавателя →
дисциплина → вкладка «Студенты».

---

## 6. Важно про статус

Это **демо-приёмка** (ТЗ v1.2), а не боевая система: `DEBUG = True`, открытый `SECRET_KEY`,
SQLite, авторегистрация без подтверждения почты, эссе в режиме `auto` проверяется по ключевым
словам. Сервер по умолчанию слушает только `127.0.0.1` (доступ из сети — явно: `--host` /
`UMK_HOST`). Перед установкой на сервер вуза — раздел 10 ТЗ и `umk/README.md`: боевой режим
включается переменной `UMK_ENV=production` (она имеет приоритет над `DEBUG=True` из окружения;
без `SECRET_KEY` и `ALLOWED_HOSTS` запуск отказывает) плюс PostgreSQL, `collectstatic`,
раздача `media`, бэкапы. Юнит-тесты безопасности: `cd umk && python manage.py test
core.tests_security_config core.tests_integrity core.tests_indexes` (29 проверок).
