#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Установщик и запускатор демо «УМК».

Весь код — чистый ASCII. Русские сообщения идут через Python, а не через cmd.exe,
поэтому они не зависят от OEM-кодировки консоли (CP866/CP1251) и не ломают .bat.

Команды:
    python installer.py            установить всё и запустить сервер на :8000
    python installer.py --port 8080
    python installer.py --smoke    установиться, поднять сервер, прогнать 34 проверки, остановить
    python installer.py --reset    удалить db.sqlite3 и media/ перед запуском
    python installer.py --host 0.0.0.0   открыть сервер для локальной сети
                                   (по умолчанию привязка только к 127.0.0.1)
"""
import os
import subprocess
import sys
import time

try:  # русские символы в любой консоли Windows
    sys.stdout.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
    sys.stderr.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ORIG_ARGV = list(sys.argv)   # аргументы пользователя (до подмены на команду сервера)
PROJ = os.path.join(HERE, 'umk')
VENV = os.path.join(PROJ, '.venv')
DEPS = ['Django>=5.2,<5.3', 'openpyxl>=3.1', 'python-docx>=1.1',
        'reportlab>=4.0', 'requests>=2.31']
FONTS = ['DejaVuSans.ttf', 'DejaVuSans-Bold.ttf']


def arg(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith('--'):
            return sys.argv[i + 1]
    return default


def venv_python():
    return (os.path.join(VENV, 'Scripts', 'python.exe') if os.name == 'nt'
            else os.path.join(VENV, 'bin', 'python'))


def run(cmd, cwd=PROJ, shell=False):
    if isinstance(cmd, list):
        print('   $ ' + ' '.join(cmd))
    else:
        print('   $ ' + cmd)
    return subprocess.run(cmd, cwd=cwd, shell=shell)


def server_bind(port):
    """SEC-NET: адрес привязки сервера разработки.

    По умолчанию — только localhost (127.0.0.1): к УМК не имеют доступа другие
    машины локальной сети. Чтобы открыть доступ коллегам по сети, запустите:
        installer.py --host 0.0.0.0          (или конкретный IP: --host 10.0.0.5)
    и добавьте этот хост/IP в ALLOWED_HOSTS (env или .env), иначе Django
    будет отклонять запросы по чужому Host.
    """
    host = arg('--host') or os.environ.get('UMK_BIND', '127.0.0.1')
    return '%s:%s' % (host, port)


def fail(msg):
    print('\n[ОШИБКА] ' + msg)
    pause()
    sys.exit(1)


def pause():
    if os.name == 'nt':
        try:
            input('\nНажмите Enter для выхода... ')
        except Exception:
            pass


def port_busy(port):
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sk:
        sk.settimeout(0.5)
        return sk.connect_ex(('127.0.0.1', int(port))) == 0


def reset_data(port):
    """Вернуть демо-данные к исходному виду.

    Если на порту уже слушает сервер, файл db.sqlite3 удалять нельзя: процесс
    Django продолжит держать старый inode и отдавать 'пройденную' базу.
    В этом случае очищаем таблицы на месте через manage.py flush.
    """
    import shutil
    db = os.path.join(PROJ, 'db.sqlite3')
    if port_busy(port) and os.path.exists(db):
        print('\n[сброс] на порту %s уже работает сервер -> очищаю БД через flush' % port)
        vp = venv_python()
        if not os.path.exists(vp):
            fail('Нужно сначала создать окружение: запустите installer.py без --reset')
        run([vp, 'manage.py', 'flush', '--no-input'])
        run([vp, 'manage.py', 'seed_demo'])
    else:
        print('\n[сброс] удаляю db.sqlite3 и media/ ...')
        if os.path.exists(db):
            os.remove(db)
    shutil.rmtree(os.path.join(PROJ, 'media'), ignore_errors=True)


def find_python():
    """Ищем интерпретатор 3.10+ , пригодный для создания venv."""
    cands = [sys.executable, 'python', 'py -3', 'python3']
    for c in cands:
        args = c.split()
        try:
            r = subprocess.run(args + ['--version'], capture_output=True, text=True)
            out = (r.stdout or r.stderr).strip()
            if 'Python 3.' in out:
                minor = int(out.split('Python 3.')[1].split()[0].split('.')[0])
                if minor >= 10:
                    print('   найден: %s  (%s)' % (c, out))
                    return args
        except Exception:
            continue
    return None


def step(n, total, text):
    print('\n[%d/%d] %s' % (n, total, text))


def ensure_fonts():
    dst = os.path.join(PROJ, 'core', 'assets', 'fonts')
    have = all(os.path.exists(os.path.join(dst, f)) for f in FONTS)
    if have:
        print('   кириллические шрифты на месте (PDF ФОС будет читаемым)')
        return
    print('   ВНИМАНИЕ: нет ' + os.path.relpath(dst, HERE))
    print('   PDF-экспорт ФОС пойдёт шрифтом Helvetica и потеряет кириллицу.')
    print('   Положите DejaVuSans.ttf и DejaVuSans-Bold.ttf в эту папку '
          '(файлы входят в архив проекта).')


def install(port):
    total = 4
    step(1, total, 'Проверка Python (нужен 3.10 или новее)...')
    py = find_python()
    if not py:
        fail('Python 3.10+ не найден. Установите его с https://python.org '
             'и обязательно поставьте галку "Add python.exe to PATH".')
    if not os.path.exists(VENV):
        step(2, total, 'Создание виртуального окружения ' + os.path.relpath(VENV, HERE) + ' ...')
        if run(py + ['-m', 'venv', VENV]).returncode != 0:
            fail('Не удалось создать venv. Попробуйте: py -3 -m venv .venv (внутри папки umk)')
    else:
        step(2, total, 'Виртуальное окружение уже существует — пропускаю')

    vp = venv_python()
    step(3, total, 'Установка зависимостей (Django, openpyxl, python-docx, reportlab, requests)...')
    if run([vp, '-m', 'pip', 'install', '-q', '--upgrade', 'pip']).returncode != 0:
        print('   pip self-upgrade не удалось — не страшно, продолжаю')
    if run([vp, '-m', 'pip', 'install', '-q', '-r',
            os.path.join(PROJ, 'requirements.txt'), 'requests']).returncode != 0:
        print('   Установка из requirements.txt не удалась, пробую пакеты напрямую...')
        if run([vp, '-m', 'pip', 'install', '-q'] + DEPS).returncode != 0:
            fail('Не удалось установить пакеты. Проверьте интернет-соединение. '
                 'Для корпоративного прокси: pip install --proxy=http://... ')

    step(4, total, 'База данных и демо-данные...')
    if run([vp, 'manage.py', 'migrate', '--no-input']).returncode != 0:
        fail('Ошибка миграций. Пришлите последние строки вывода.')
    if run([vp, 'manage.py', 'seed_demo']).returncode != 0:
        fail('Ошибка загрузки демо-данных. Пришлите последние строки вывода.')
    ensure_fonts()
    return vp


def wait_up(vp, port, timeout=40):
    import urllib.request
    url = 'http://127.0.0.1:%s/login/' % port
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            code = urllib.request.urlopen(url, timeout=3).status
            if code == 200:
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def smoke(vp, port):
    print('\n=== Проверка приёмочного сценария (34 проверки) ===')
    flags = 0x08000000 if os.name == 'nt' else 0  # CREATE_NO_WINDOW
    srv = subprocess.Popen([vp, 'manage.py', 'runserver', server_bind(port), '--noreload'],
                           cwd=PROJ, creationflags=flags,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_up(vp, port):
            print('[ОШИБКА] сервер не поднялся на порту %s. Закройте другое приложение '
                  'на этом порту или запустите с --port 8080' % port)
            return 1
        r = subprocess.run([vp, 'smoke_test.py', '--fresh'], cwd=PROJ,
                           env=dict(os.environ, UMK_BASE='http://127.0.0.1:%s' % port))
        return r.returncode
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:
            srv.kill()


def main():
    if not os.path.exists(os.path.join(PROJ, 'manage.py')):
        fail('Рядом с installer.py нет папки umk с файлом manage.py внутри. Распакуйте архив '
             'полностью (правой кнопкой -> "Извлечь всё") и запускайте installer.py из той же папки, '
             'где лежит umk. Из архива по двойному клику запускать нельзя — Windows создаёт временную папку.')

    port = arg('--port', '8000')
    if '--reset' in ORIG_ARGV:
        reset_data(port)

    want_smoke = '--smoke' in ORIG_ARGV
    vp = install(port)

    if want_smoke:
        code = smoke(vp, port)
        print('\nИтог проверки: %s' % ('ВСЁ ЗЕЛЁНОЕ' if code == 0 else 'есть падения, см. выше'))
        pause()
        sys.exit(code)

    print('\nГотово. Сервер стартует на http://127.0.0.1:%s' % port)
    print('   Вход преподавателя:  teacher / teacher123')
    print('   Вход студента:       student1 / student123')
    print('   Админка Django:      /admin/  (teacher / teacher123)')
    print('\nОстановка сервера: Ctrl+C в этом окне.')
    print('Откроется через несколько секунд. Если страница не появилась — введите адрес в браузере вручную.\n')
    if port_busy(port):
        fail('Порт %s уже занят другим сервером. Закройте его или запустите: '
             'installer.py --port 8080' % port)
    cmd = [vp, 'manage.py', 'runserver', server_bind(port), '--noreload']
    try:                      # os.execv на Windows плохо переносит пробелы в пути -> subprocess
        subprocess.run(cmd, cwd=PROJ)
    except KeyboardInterrupt:
        print('\nСервер остановлен.')
    sys.exit(0)


if __name__ == '__main__':
    main()
