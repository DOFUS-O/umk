# -*- coding: utf-8 -*-
"""Пакет представлений.

Восстановлен при переносе проекта: в экспорте диалога содержимое `__init__.py`
не сохранилось, а `core/urls.py` обращается к представлениям как к атрибутам
пакета (`v.root`, `v.dashboard`, ...). Реэкспортируем всё из модулей ролей.
"""
from .auth import *          # noqa: F401,F403
from .teacher import *       # noqa: F401,F403
from .student import *       # noqa: F401,F403
from .files import *         # noqa: F401,F403

from . import auth, teacher, student, files  # noqa: F401
