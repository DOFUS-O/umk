# -*- coding: utf-8 -*-
"""Контекстные процессоры шаблонов."""
from django.conf import settings


def registration_settings(request):
    """SEC-REG: доступность саморегистрации для шапки (ссылка «Регистрация»)."""
    return {'allow_self_registration': getattr(settings, 'ALLOW_SELF_REGISTRATION', True)}
