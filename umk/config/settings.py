"""Конфигурация УМК.

SEC-CFG: секреты и режим работы берутся из переменных окружения (.env в корне
проекта подхватывается автоматически, если установлен python-dotenv).
Без переменных окружения проект работает в локальном демо-режиме:
DEBUG=True, localhost-only, dev-ключ (явно помечен как небоевой).
"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


# --- ENV: необязательный .env -------------------------------------------------
def _load_dotenv(path):
    """Мини-парсер .env (KEY=VALUE, # комментарии). Не перекрывает уже заданные
    переменные окружения. python-dotenv используется, если установлен."""
    try:
        from dotenv import load_dotenv          # опционально
        load_dotenv(path)
        return
    except ImportError:
        pass
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)


_load_dotenv(BASE_DIR.parent / '.env')      # репозиторий/umk/../.env
_load_dotenv(BASE_DIR / '.env')             # репозиторий/umk/.env


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ('1', 'true', 'yes', 'on', 'да')


def env_list(name, default=None):
    v = os.environ.get(name)
    if not v:
        return list(default or [])
    return [x.strip() for x in v.split(',') if x.strip()]


# --- DEBUG ---------------------------------------------------------------------
# Боевой режим включается одной переменной: UMK_ENV=production (или DEBUG=False).
# UMK_ENV=production имеет безусловный приоритет: случайный/наследованный
# DEBUG=True из окружения или .env не может «размонтировать» боевой режим
# (иначе production-запуск тихо остаётся с DEBUG=True — дыра SEC-CFG).
IS_PROD = env('UMK_ENV', '').strip().lower() == 'production'
if IS_PROD:
    if env('DEBUG') and env_bool('DEBUG', False):
        # Конфликт конфигурации игнорируем в безопасную сторону, но предупреждаем.
        import warnings
        warnings.warn('UMK_ENV=production: переменная окружения DEBUG=True '
                      'проигнорирована (боевой режим всегда DEBUG=False).',
                      RuntimeWarning)
    DEBUG = False
else:
    DEBUG = env_bool('DEBUG', True)

# --- SECRET_KEY ----------------------------------------------------------------
if env('SECRET_KEY'):
    SECRET_KEY = env('SECRET_KEY')
elif DEBUG:
    # Демо-режим: постоянный dev-ключ (перезапуск не инвалидирует сессии).
    # Явно небоевой — боевой режим требует SECRET_KEY (см. проверку ниже).
    SECRET_KEY = 'demo-insecure-key-umk-mvp'
else:
    SECRET_KEY = secrets.token_urlsafe(50)   # временная защита от запуска вслепую

# --- ALLOWED_HOSTS (без wildcard) -----------------------------------------------
if env('ALLOWED_HOSTS'):
    ALLOWED_HOSTS = env_list('ALLOWED_HOSTS')
elif DEBUG:
    # локальный запуск + любой хост localhost/IP разработки
    ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]']
else:
    ALLOWED_HOSTS = []

if not DEBUG:
    if not env('SECRET_KEY'):
        raise RuntimeError(
            'SECRET_KEY не задан. Боевой режим (UMK_ENV=production) требует '
            'собственного ключа: SECRET_KEY=<32+ символов> в окружении или .env.')
    if not ALLOWED_HOSTS:
        raise RuntimeError(
            'ALLOWED_HOSTS пуст. В боевом режиме перечислите домены через запятую: '
            'ALLOWED_HOSTS=umk.company.local,10.0.0.5')

# CSRF_TRUSTED_ORIGINS: из ENV; по умолчанию — явно перечисленные localhost
# (никаких wildcard 'http://*' — только конкретные схемы://хост[:порт]).
CSRF_DEFAULT_ORIGINS = ['http://localhost:8000', 'http://127.0.0.1:8000',
                        'https://localhost:8000', 'https://127.0.0.1:8000']
if env('CSRF_TRUSTED_ORIGINS'):
    CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS')
else:
    CSRF_TRUSTED_ORIGINS = list(CSRF_DEFAULT_ORIGINS)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'core' / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                # SEC-REG: шаблоны скрывают ссылку «Регистрация» в закрытом режиме
                'core.context_processors.registration_settings',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_USER_MODEL = 'core.User'

# SEC-PWD: политика паролей — минимум 8 символов + тривиальные пароли (common-passwords)
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': 8}},
    {'NAME': 'core.validators.CommonPasswordValidator'},
]

# SEC-PWD: PBKDF2 фиксируем явно (дефолт Django, но требования AUTH-1/NFR-2)
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
]

# SEC-LIMIT: rate limiting (django-ratelimit) — защита от брутфорса на login/register/join
RATELIMIT_ENABLE = True

# Счётчики django-ratelimit храним в кэше (LocMem по умолчанию; боевой режим —
# Redis через CACHE_URL, чтобы лимиты работали корректно на нескольких воркерах).
_CACHE_URL = env('CACHE_URL')
if _CACHE_URL:
    CACHES = {'default': {'BACKEND': 'django_redis.cache.RedisCache',
                          'LOCATION': _CACHE_URL,
                          'OPTIONS': {'CLIENT_CLASS': 'django_redis.client.DefaultClient'}}}
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'umk-default',
        }
    }

LANGUAGE_CODE = 'ru'
TIME_ZONE = 'Europe/Moscow'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
MEDIA_ROOT = BASE_DIR / 'media'
MEDIA_URL = '/media/'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'

# --- SEC-NET: обратный прокси, HTTPS/HSTS, безопасные cookies ------------------
# Работа за reverse proxy (nginx) включается явно: TRUST_PROXY=True.
# По умолчанию — False: заголовки X-Forwarded-* игнорируются (нельзя подделать Host).
TRUST_PROXY = env_bool('TRUST_PROXY', False)
USE_X_FORWARDED_HOST = TRUST_PROXY
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') if TRUST_PROXY else None

# В боевом режиме HTTPS включён по умолчанию (отключается только явным
# SECURE_SSL_REDIRECT=False — например, если TLS терминируется балансировщиком
# без проброса X-Forwarded-Proto, что следует считать ошибкой конфигурации).
SECURE_SSL_REDIRECT = env_bool('SECURE_SSL_REDIRECT', IS_PROD)

if not DEBUG:
    # HSTS: не менее 1 года + поддомены (SECONDS=31536000)
    SECURE_HSTS_SECONDS = int(env('SECURE_HSTS_SECONDS', '31536000'))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool('SECURE_HSTS_INCLUDE_SUBDOMAINS', True)
    SECURE_HSTS_PRELOAD = env_bool('SECURE_HSTS_PRELOAD', False)
else:
    SECURE_HSTS_SECONDS = int(env('SECURE_HSTS_SECONDS', '0'))

# Шифрование cookies сессии/CSRF при HTTPS (в демо по умолчанию выключено,
# т.к. сервер локальный http; в бою включено).
SESSION_COOKIE_SECURE = env_bool('SESSION_COOKIE_SECURE', not DEBUG)
CSRF_COOKIE_SECURE = env_bool('CSRF_COOKIE_SECURE', not DEBUG)

# Прочие защитные заголовки (безопасны и для http-демо)
SESSION_COOKIE_HTTPONLY = True            # Django default, фиксируем явно
SESSION_COOKIE_SAMESITE = env('SESSION_COOKIE_SAMESITE', 'Lax')
CSRF_COOKIE_SAMESITE = env('CSRF_COOKIE_SAMESITE', 'Lax')
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'SAMEORIGIN'

MAX_UPLOAD_MB = int(env('MAX_UPLOAD_MB', '50'))

# --- SEC-REG: закрытая регистрация ---------------------------------------------
# Демо (start.bat / run_demo.sh) включает открытую саморегистрацию студентов.
# Боевой режим по умолчанию ЗАКРЫТ: аккаунты создаёт администратор, либо вход
# по коду приглашения дисциплины + разрешённым доменам e-mail.
ALLOW_SELF_REGISTRATION = env_bool('ALLOW_SELF_REGISTRATION', DEBUG)
# Ограничение саморегистрации корпоративными доменами (пусто = без ограничений).
# Пример: REGISTRATION_ALLOWED_EMAIL_DOMAINS=company.ru,itcompany.example
REGISTRATION_ALLOWED_EMAIL_DOMAINS = [d.lower().lstrip('@')
                                      for d in env_list('REGISTRATION_ALLOWED_EMAIL_DOMAINS')]
