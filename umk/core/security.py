# -*- coding: utf-8 -*-
"""Серверные механизмы безопасности (NFR-2, SEC-*).

- SEC-PWD:   политика паролей (минимум 8 символов, запрет тривиальных);
- SEC-FILE:  проверка MIME по magic bytes (filetype) — защита от подмены расширения;
- SEC-XSS:   санитизация пользовательского HTML/text (bleach), вывод в шаблонах — только plain text;
- SEC-LIMIT: rate limiting на login/register/join (django-ratelimit, 5/минуту);
- SEC-SIZE:  ограничение длины текстовых полей (защита от DoS через огромные POST).
"""
import json

import bleach
import filetype
from django import forms
from django.conf import settings
from django.utils import timezone

# --- SEC-SIZE: лимиты длин текстовых полей (символы) -----------------------
MAX_TEXT_LEN = 10_000          # Question.text, FOSItem.text, AttemptAnswer.answer и т.п.
MAX_SHORT_LEN = 2_000          # пояснения, критерии, комментарии преподавателя
MAX_ANSWER_JSON_BYTES = 16_384  # сериализованный JSON ответа студента (TEST-5 / save/)

# --- SEC-PWD: тривиальные пароли (в нижнем регистре) ------------------------
COMMON_PASSWORDS = {
    '123456', '1234567', '12345678', '12345', '123456789', '1234567890',
    'password', 'passw0rd', 'qwerty', 'qwertyuiop', 'azerty', '111111',
    '000000', 'abc123', 'admin', 'administrator', 'letmein', 'iloveyou',
    'monkey', 'dragon', 'sunshine', 'princess', 'football', 'baseball',
    'welcome', 'hello', 'master', 'login', 'starwars', 'пароль', 'пароли',
    'кнопка', 'пользователь', 'админ', 'студент', 'преподаватель', 'школа',
    'институт', 'универ', 'университет', 'умк', '123123', '654321',
}


def validate_password_strength(password: str):
    """Возвращает список ошибок политики паролей (пустой список = пароль проходит).

    Политика (SEC-PWD): минимум 8 символов, не из списка тривиальных.
    Проверка вызывается на сервере (форма регистрации) и дублируется на клиенте.
    """
    errors = []
    pwd = password or ''
    if len(pwd) < 8:
        errors.append('Пароль должен содержать не менее 8 символов')
    if pwd.lower() in COMMON_PASSWORDS:
        errors.append('Пароль слишком простой — используйте нетривиальный пароль')
    if pwd.isdigit() and len(pwd) >= 8:
        errors.append('Пароль не должен состоять только из цифр')
    return errors


# --- SEC-FILE: соответствие разрешённых расширений magic-сигнатурам ---------
# filetype kind -> допустимые расширения (NFR-2: расширение + содержимое)
KIND_EXT_MAP = {
    'pdf': {'pdf'},
    'document': {'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'txt', 'md'},
    'xml': {'docx', 'xlsx', 'pptx', 'xml'},  # OOXML-файлы определяются как xml/zip
    'compressed': {'zip', 'docx', 'xlsx', 'pptx', 'odt', 'ods', 'odp'},
    'ebook': {},
    'audio': {},
    'video': {},
    'archive': {'zip'},
}

IMAGE_KINDS = {'image'}


def detect_file_kind(name: str, head: bytes):
    """Определяет тип содержимого по magic bytes (filetype).

    Возвращает строку kind ('pdf', 'png', 'zip', ...) или None, если не распознано.
    Для txt/md/html подпись отсутствует — это нормально, проверяется отдельно.
    """
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext in ('txt', 'md'):
        # Текстовые форматы не имеют magic bytes: считаем текстом, если нет
        # двоичных сигнатур исполняемых файлов в начале.
        binary_markers = (b'MZ', b'\x7fELF', b'#!/', b'%PDF')
        if any(head.startswith(m) for m in binary_markers[:-1]) or b'\x00' in head:
            return None
        return 'text'
    kind = filetype.guess(head)
    return kind.mime if kind else None


def validate_upload(name: str, size: int, head: bytes, allowed_ext: set,
                    max_mb: int, require_known_kind=True):
    """Серверная валидация загружаемого файла: расширение + размер + magic bytes.

    Возвращает сообщение об ошибке (str) или None, если файл допустим.
    """
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in allowed_ext:
        return 'Недопустимый формат. Разрешено: ' + ', '.join(sorted(allowed_ext))
    if size > max_mb * 1024 * 1024:
        return f'Файл больше {max_mb} МБ'
    detected = detect_file_kind(name, head)
    if detected is None:
        if require_known_kind:
            return 'Содержимое файла не соответствует допустимым форматам (проверка magic bytes)'
        return None
    if detected == 'text':
        return None
    # image/* — совпадение с jpg/png и т.д. уже подтверждено сигнатурой
    if detected.startswith('image/'):
        if ext not in ('png', 'jpg', 'jpeg', 'gif'):
            return f'Содержимое файла — изображение, но расширение «.{ext}» не подходит'
        return None
    if detected in KIND_EXT_MAP:
        if ext not in KIND_EXT_MAP[detected]:
            return (f'Содержимое файла распознаётся как «{detected}», '
                    f'что не соответствует расширению «.{ext}»')
        return None
    # Распознан тип, которого нет в белом списке (exe, js, html, ...)
    return f'Файлы типа «{detected}» запрещены'


# --- SEC-XSS: санитизация текста --------------------------------------------
def sanitize_text(value, max_len=MAX_TEXT_LEN):
    """Очищает пользовательский текст от HTML/скриптов и обрезает по длине.

    Все поля, которые потом отображаются в шаблонах (Question.text, FOSItem.text,
    комментарии преподавателя), проходят через эту функцию на этапе сохранения.
    Теги вырезаются целиком (strip=True), поэтому в БД хранится plain text;
    шаблоны дополнительно экранируют вывод по умолчанию Django.
    """
    if value is None:
        return value
    cleaned = bleach.clean(str(value), tags=[], attributes={}, strip=True)
    return cleaned[:max_len]


def answer_within_limits(answer) -> bool:
    """Проверка размера ответа студента перед сохранением (TEST-5, автоавтосейв)."""
    try:
        return len(json.dumps(answer, ensure_ascii=False)) <= MAX_ANSWER_JSON_BYTES
    except (TypeError, ValueError):
        return False


# --- INT-2: оптимистичная блокировка ----------------------------------------
class OptimisticLockMixin:
    """Защита от перезаписи параллельных правок («lost update»).

    В форму добавляется скрытое поле `_lock` — сериализованный `updated_at`
    записи на момент открытия формы. При сохранении выполняется условный UPDATE
    (`filter(pk=..., updated_at=<полученное>).update(...)`): если другая сессия
    уже изменила запись, затронутых строк нет — форма возвращает ошибку, и
    пользователь видит актуальную версию вместо молчаливой перезаписи.
    Требуется модель с полем `updated_at`.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None and self.instance.pk:
            stamp = getattr(self.instance, 'updated_at', None)
            initial = int(stamp.timestamp() * 1_000_000) if stamp else ''
        else:
            initial = ''
        self.fields['_lock'] = forms.CharField(required=False, widget=forms.HiddenInput(),
                                               initial=initial)

    def clean__lock(self):
        raw = self.cleaned_data.get('_lock') or ''
        try:
            return int(raw)
        except ValueError:
            return None

    def _conflict_error(self):
        model_name = getattr(self._meta.model._meta, 'verbose_name', 'запись')
        raise forms.ValidationError(
            f'{str(model_name).capitalize()} была изменена в другой сессии. Сохранение отменено, '
            f'чтобы не перезаписать чужие правки. Обновите страницу и повторите изменения (INT-2).'
        )

    def _stamp_to_dt(self, micro):
        from datetime import datetime, timezone as tz
        dt = datetime.fromtimestamp(micro / 1_000_000, tz=tz.utc)
        return timezone.localtime(dt) if settings.USE_TZ else dt

    def save(self, commit=True):
        instance = super().save(commit=False)
        if not commit or not instance.pk:
            return instance
        new_stamp = timezone.now()
        fields = [f.name for f in instance._meta.concrete_fields
                  if f.attname not in ('id', 'updated_at')]
        values = {f: getattr(instance, f) for f in fields}
        values['updated_at'] = new_stamp
        qs = type(instance)._default_manager.filter(pk=instance.pk)
        lock = self.cleaned_data.get('_lock')
        if lock is not None:
            # Условие «никто не трогал запись с момента открытия формы»:
            # если UPDATE не затронул ни одной строки — был параллельный редактор.
            qs = qs.filter(updated_at=self._stamp_to_dt(lock))
        if qs.update(**values) == 0:
            self._conflict_error()
        instance.updated_at = new_stamp
        return instance
