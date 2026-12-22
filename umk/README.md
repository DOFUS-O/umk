# УМК MVP — учебно-методический комплекс дисциплин

Django-приложение по ТЗ версии 1.2 (34 проверки приёмочного смоук-теста, все проходят).

## Быстрый старт

```bash
./run_demo.sh          # venv → зависимости → миграции → демо-данные → сервер на 127.0.0.1:8000
                       # доступ из локальной сети: UMK_HOST=0.0.0.0 ./run_demo.sh
```

или вручную:

```bash
cd umk
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt requests
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload   # сеть: 0.0.0.0:8000
```

Сервер: `http://localhost:8000` · админка: `/admin/`

## Демо-доступы (создаёт `seed_demo`)

| Роль | Логин | Пароль |
|---|---|---|
| Преподаватель | `teacher` | `teacher123` |
| Студент | `student1` | `student123` |
| Студент | `student2` | `student123` |

Дисциплины: «Программирование на Python», «Базы данных и SQL», «Высшая математика».
Коды приглашения — 8 символов из алфавита A–Z/2–9 без похожих (`0/O`, `1/I`), генерируются при сидинге, печатаются в выводе
`seed_demo` и видны преподавателю во вкладке «Студенты» (кнопка перегенерации — `AUTH-4`).

## Приёмочный смоук-тест

```bash
.venv/bin/python smoke_test.py --fresh     # пересоздаёт БД и прогоняет 34 проверки
```

`--fresh` обязателен для повторяемого запуска: тест регистрирует студента, импортирует
8 вопросов из шаблона и завершает очередь ручной проверки, то есть меняет состояние БД.
Отчёт предыдущего прогона — `smoke_report.txt`.

## Стек и структура

Python 3.11 · Django 5.2 · SQLite (демо) · python-docx · openpyxl · reportlab · requests

```
umk/
├── config/                settings, urls, wsgi
├── core/
│   ├── models.py          User(teacher|student), Discipline, UMKVersion, RPD, NormEntry,
│   │                      Competency, Material, Question(8 типов), Assessment,
│   │                      AssessmentQuestion, FOSItem, Enrollment, Attempt, AttemptAnswer
│   ├── services/          grading (варианты, автопроверка, finalize), norms (калькулятор
│   │                      часов, нормы 16/250 ч), imports (Excel/CSV), exports (ФОС
│   │                      DOCX/PDF, журнал XLSX/CSV, статистика)
│   ├── views/             auth, teacher, student, files (защищённая выдача)
│   ├── templates/         35 шт.: teacher/ (24), student/ (5), auth/ (3), partials (2), base
│   ├── assets/fonts/      DejaVuSans(+Bold) — кириллица в PDF
│   └── management/commands/seed_demo.py
└── smoke_test.py
```

Ключевые настройки (`config/settings.py`): `AUTH_USER_MODEL='core.User'`, пороги 5/4/3 =
85/70/55 (настраиваются на версии УМК), `MAX_UPLOAD_MB=50`, `LANGUAGE_CODE='ru'`
(числа выводятся с запятой — учтено в проверках), `DEBUG=True` — только для демо.

## Замечания по переносу на сервер вуза

1. `DEBUG=False`, свой `SECRET_KEY`, `ALLOWED_HOSTS` по домену.
2. PostgreSQL: заменить блок `DATABASES`, `.venv/bin/pip install psycopg2-binary`.
3. Файлы: `MEDIA_ROOT` на постоянный том + раздача через nginx (`X-Accel-Redirect`) либо
   оставить `views/files.py` — он проверяет зачисление перед выдачей.
4. Статика: `python manage.py collectstatic` и отдача из веб-сервера.
5. `USE_X_FORWARDED_HOST` / `SECURE_PROXY_SSL_HEADER('HTTP_X_FORWARDED_PROTO','https')`
   уже включены под reverse proxy — добавить HTTPS и `CSRF_TRUSTED_ORIGINS` по домену.
6. Кириллические PDF: DejaVu уже лежит в `core/assets/fonts/` (иначе `exports.py`
   молча откатывается на Helvetica и теряет кириллицу).
� Helvetica и теряет кириллицу).
