# -*- coding: utf-8 -*-
"""Валидаторы паролей (SEC-PWD)."""
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from .security import COMMON_PASSWORDS


class CommonPasswordValidator:
    """Запрет тривиальных паролей (123456, password, qwerty и т.п.)."""

    def validate(self, password, user=None):
        if password.lower() in COMMON_PASSWORDS:
            raise ValidationError(
                _('Этот пароль слишком простой. Используйте нетривиальный пароль.'),
                code='password_too_common',
            )

    def get_help_text(self):
        return _('Пароль не должен быть из списка простых (123456, password, qwerty…).')
