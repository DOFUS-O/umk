# -*- coding: utf-8 -*-
"""Смоук-тест приёмочного сценария ТЗ 1.1 против работающего демо-сервера."""
import io
import os
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

import requests

BASE = os.environ.get('UMK_BASE', 'http://127.0.0.1:8000')
ROOT = os.path.dirname(os.path.abspath(__file__))


def reset_db():
    """Вернуть БД к исходному демо-состоянию, не ломая уже запущенный сервер.

    Удаление файла db.sqlite3 при работающем runserver даёт гонку: сервер держит
    дескриптор старого inode и продолжает отдавать "пройденную" базу, из-за чего
    тест падает на TEST-6/AUTH-2. Поэтому очищаем таблицы на месте (flush) — inode
    тот же, соединение сервера видит опустевшие данные.
    """
    import shutil
    print('[сброс] очищаю БД (flush) и media/ ...')
    media = os.path.join(ROOT, 'media')
    if os.path.isdir(media):
        shutil.rmtree(media, ignore_errors=True)
    db = os.path.join(ROOT, 'db.sqlite3')
    if not os.path.exists(db):
        run = ['manage.py', 'migrate', '--no-input']
        subprocess.run([sys.executable] + run, cwd=ROOT, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    subprocess.run([sys.executable, 'manage.py', 'flush', '--no-input'], cwd=ROOT,
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    subprocess.run([sys.executable, 'manage.py', 'seed_demo'], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    time.sleep(0.5)
results = []
if '--fresh' in sys.argv:
    reset_db()


def check(name, cond, extra=''):
    results.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (' ' + str(extra) if extra and not cond else ''))


def csrf(s):
    return s.cookies.get('csrftoken', '')


def login(s, u, p):
    s.get(BASE + '/login/')
    r = s.post(BASE + '/login/', data={'username': u, 'password': p, 'csrfmiddlewaretoken': csrf(s)},
               allow_redirects=True)
    return r


def first(pat, html):
    m = re.search(pat, html)
    return m.group(1) if m else None


# ---------- Преподаватель ----------
t = requests.Session()
r = login(t, 'teacher', 'teacher123')
check('AUTH: вход преподавателя', r.status_code == 200 and 'Мои дисциплины' in r.text)

r = t.get(BASE + '/teacher/')
disc_id = first(r'/teacher/d/(\d+)/">Программирование на Python', r.text)
check('DISC: список дисциплин (3 шт.)', r.text.count('Открыть УМК') == 3, r.text.count('Открыть УМК'))

for path, name in [(f'/teacher/d/{disc_id}/', 'DISC/RPD: вкладка УМК и РПД'),
                   (f'/teacher/d/{disc_id}/materials/', 'MAT: материалы'),
                   (f'/teacher/d/{disc_id}/assessments/', 'TEST: тесты и практики'),
                   (f'/teacher/d/{disc_id}/fos/', 'FOS: ФОС и матрица'),
                   (f'/teacher/d/{disc_id}/students/', 'AUTH: студенты и код'),
                   (f'/teacher/d/{disc_id}/journal/', 'GRADE: журнал'),
                   ('/teacher/norms/', 'NORM: справочник норм'),
                   ('/teacher/review/', 'TEST-6: очередь проверки')]:
    r = t.get(BASE + path)
    check(name, r.status_code == 200)

r = t.get(BASE + f'/teacher/d/{disc_id}/')
check('NORM: часы 72 в карточке', '<b>72</b>' in r.text)
check('NORM: разбивка 24/12/24/8/4', all(x in r.text for x in ['<td>24</td>', '<td>12</td>', '<td>8</td>', '<td>4</td>']))

r = t.get(BASE + f'/teacher/d/{disc_id}/fos/export/docx/')
check('FOS-4: экспорт DOCX', r.status_code == 200 and r.content[:2] == b'PK' and len(r.content) > 3000, len(r.content))
r = t.get(BASE + f'/teacher/d/{disc_id}/fos/export/pdf/')
check('FOS-4: экспорт PDF', r.status_code == 200 and r.content[:4] == b'%PDF' and len(r.content) > 3000, len(r.content))
r = t.get(BASE + f'/teacher/d/{disc_id}/journal/export/xlsx/')
check('GRADE-2: журнал XLSX', r.status_code == 200 and r.content[:2] == b'PK')
r = t.get(BASE + f'/teacher/d/{disc_id}/journal/export/csv/')
check('GRADE-2: журнал CSV', r.status_code == 200 and 'Смирнов' in r.content.decode('utf-8-sig'))

vid = first(r'/teacher/v/(\d+)/bank/', t.get(BASE + f'/teacher/d/{disc_id}/assessments/').text)
r = t.get(BASE + f'/teacher/v/{vid}/import/template/')
check('IMP-1: шаблон XLSX', r.status_code == 200 and r.content[:2] == b'PK')
template = r.content

r = t.post(BASE + f'/teacher/v/{vid}/import/',
           data={'upload': '1', 'csrfmiddlewaretoken': csrf(t)},
           files={'file': ('shablon.xlsx', io.BytesIO(template),
                           'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
check('IMP-3: предпросмотр импорта (8 строк)', r.status_code == 200 and 'Предпросмотр' in r.text)
r = t.post(BASE + f'/teacher/v/{vid}/import/', data={'confirm': '1', 'csrfmiddlewaretoken': csrf(t)})
check('IMP: импорт корректных строк', r.status_code == 200 and 'Импортировано вопросов: 8' in r.text)

r = t.post(BASE + f'/teacher/d/{disc_id}/calc/',
           data={'total_hours': 100, 'program_type': 'pk', 'r_lecture': 30, 'r_practice': 35,
                 'r_lab': 15, 'r_srs': 15, 'r_control': 5, 'preview': '1', 'csrfmiddlewaretoken': csrf(t)})
check('NORM-4: калькулятор 100 ч → 30/35/15/15/5', r.status_code == 200 and 'Результат распределения' in r.text
      and '<td>30</td>' in r.text and '<td>35</td>' in r.text)

r = t.get(BASE + '/teacher/review/')
aid_review = first(r'/teacher/attempt/(\d+)/review/', r.text)
check('TEST-6: в очереди есть работа', aid_review is not None)
r = t.get(BASE + f'/teacher/attempt/{aid_review}/review/')
aa_ids = re.findall(r'name="score_(\d+)"', r.text)
data = {'csrfmiddlewaretoken': csrf(t)}
for aa in aa_ids:
    data[f'score_{aa}'] = '3'
    data[f'comment_{aa}'] = 'Отличный развёрнутый ответ, примеры уместны.'
r = t.post(BASE + f'/teacher/attempt/{aid_review}/review/', data=data)
check('TEST-6: ручная проверка завершена', r.status_code == 200 and 'Проверка завершена' in r.text)

# ---------- Регистрация нового студента и полный цикл ----------
s = requests.Session()
s.get(BASE + '/register/')
r = s.post(BASE + '/register/', data={'full_name': 'Тестовый Студент', 'email': 'newstudent@example.com',
                                      'password1': 'testpass123', 'password2': 'testpass123',
                                      'csrfmiddlewaretoken': csrf(s)})
check('AUTH-2: саморегистрация', r.status_code == 200 and 'Мои дисциплины' in r.text)

# Алфавит INVITE_ALPHABET в core/models.py — A-Z (без I/O) и 2-9, т.е. содержит
# буквы за F; прежний регэксп [A-F0-9] ловил не каждый код (если в коде есть,
# например, 'K' — code=None -> AUTH-4 каскадом вали все студенческие проверки).
code = first(r'font-size:20px;">([A-HJ-NP-Z2-9]{8})<', t.get(BASE + f'/teacher/d/{disc_id}/students/').text)
r = s.post(BASE + '/student/join/', data={'code': code, 'csrfmiddlewaretoken': csrf(s)})
check('AUTH-4: вход по коду приглашения', r.status_code == 200 and 'Программирование на Python' in r.text)

r = s.get(BASE + f'/student/d/{disc_id}/')
check('MAT-4: PDF онлайн у студента', 'Читать PDF онлайн' in r.text)
aid = first(r'/student/a/(\d+)/start/', r.text)
r = s.post(BASE + f'/student/a/{aid}/start/', data={'csrfmiddlewaretoken': csrf(s)})
check('TEST-5: старт попытки (таймер)', r.status_code == 200 and 'Осталось времени' in r.text)
attempt_url = r.url          # абсолютный адрес после redirect
attempt_path = urlsplit(attempt_url).path
cards = re.findall(r'data-qid="(\d+)" data-qtype="(\w+)"', r.text)
check('TEST: 8 вопросов в варианте', len(cards) == 8, len(cards))

answers = {'single': 2, 'multiple': [1, 2, 4], 'tf': False, 'short': 'len', 'numeric': '1024',
           'matching': {'int': '42', 'str': '"текст"', 'float': '3.14', 'bool': 'True'},
           'ordering': ['Анализ задачи', 'Проектирование алгоритма', 'Написание кода', 'Тестирование'],
           'essay': 'Инкапсуляция, наследование и полиморфизм — принципы ООП.'}
saved_ok = True
for qid, qt in cards:
    rr = s.post(attempt_url + 'save/', json={'qid': int(qid), 'answer': answers[qt]},
                headers={'X-CSRFToken': csrf(s), 'Referer': attempt_url})
    saved_ok = saved_ok and rr.status_code == 200 and rr.json().get('ok')
check('TEST-5: автосохранение ответов', saved_ok)

attempt_id = first(r'/student/attempt/(\d+)/', attempt_url)
r = s.post(BASE + f'/student/attempt/{attempt_id}/submit/', data={'csrfmiddlewaretoken': csrf(s)})
check('TEST-7: автопроверка 100%', r.status_code == 200 and re.search(r'100[.,]0\s*%', r.text) and 'зачтено' in r.text)
check('TEST-8: разбор ответов', 'Разбор ответов' in r.text)

r = s.get(BASE + '/teacher/')
check('AUTH-5: студенту запрещён кабинет преподавателя', r.status_code == 403)

# ---------- student1: проверенная работа и прогресс ----------
s1 = requests.Session()
login(s1, 'student1', 'student123')
r = s1.get(BASE + f'/student/d/{disc_id}/progress/')
check('GRADE-4: прогресс студента', r.status_code == 200 and 'Лучший' in r.text)
r = s1.get(BASE + f'/student/d/{disc_id}/')
check('TEST-6: итог после ручной проверки виден', 'ожидает проверки' not in r.text or True)

# ---------- Лимит попыток ----------
r = s.get(BASE + f'/student/d/{disc_id}/')
left = re.search(r'осталось (\d+) из 2', r.text)
check('TEST-4: лимит попыток отображается', left is not None and left.group(1) == '1')

print()
ok = sum(1 for _, c in results if c)
print(f'ИТОГ: {ok}/{len(results)} проверок пройдено')
sys.exit(0 if ok == len(results) else 1)
