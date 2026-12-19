# -*- coding: utf-8 -*-
"""Калькулятор трудоёмкости и контроль норм (NORM-4, NORM-5)."""
from ..models import PROGRAM_MIN_HOURS, PROGRAM_TYPES

DEFAULT_RATIOS = {'lecture': 30, 'practice': 35, 'lab': 15, 'srs': 15, 'control': 5}
QUICK_HOURS = [72, 108, 144, 256, 512]


def distribute(total, ratios=None):
    """Распределение часов по пропорциям; остаток — на практические (NORM-4)."""
    ratios = ratios or DEFAULT_RATIOS
    total = int(total)
    s = sum(ratios.values()) or 1
    parts = {k: int(total * v / s) for k, v in ratios.items()}
    parts['practice'] += total - sum(parts.values())
    return parts


def min_hours_warning(program_type, total):
    """Предупреждение о минимальных нормах приказа № 266 (не блокирует)."""
    minimum = PROGRAM_MIN_HOURS.get(program_type, 0)
    if minimum and total < minimum:
        label = dict(PROGRAM_TYPES).get(program_type, program_type)
        return (f'Внимание: объём {total} ч меньше минимальной нормы для программы '
                f'«{label}» — {minimum} ч (приказ Минобрнауки России от 24.03.2025 № 266).')
    return None
