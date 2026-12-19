# -*- coding: utf-8 -*-
"""Импорт вопросов из XLSX/CSV по шаблону (IMP-1…IMP-3)."""
import csv
import io

from openpyxl import Workbook, load_workbook

from ..models import Competency, QT_LABELS

COLUMNS = ['Тип вопроса', 'Текст вопроса', 'Баллы', 'Компетенция',
           'Варианты (через ;)', 'Правильный ответ / эталоны / пары',
           'Ключевые слова (эссе, через ;)', 'Проверка эссе (авто/ручная)', 'Пояснение']

TYPE_ALIASES = {
    'single': 'single', 'одиночный': 'single', 'одиночный выбор': 'single',
    'multiple': 'multiple', 'множественный': 'multiple', 'множественный выбор': 'multiple',
    'tf': 'tf', 'верно/неверно': 'tf', 'true/false': 'tf', 'да/нет': 'tf',
    'short': 'short', 'текст': 'short', 'короткий текст': 'short', 'короткий текстовый ответ': 'short',
    'numeric': 'numeric', 'число': 'numeric', 'числовой': 'numeric', 'числовой ответ': 'numeric',
    'matching': 'matching', 'соответствие': 'matching',
    'ordering': 'ordering', 'порядок': 'ordering', 'последовательность': 'ordering',
    'essay': 'essay', 'эссе': 'essay', 'развернутый ответ': 'essay', 'развёрнутый ответ': 'essay',
}


def read_rows(upload):
    """Читает загруженный XLSX/CSV в список списков (без строки заголовков)."""
    name = (getattr(upload, 'name', '') or '').lower()
    data = upload.read()
    rows = []
    if name.endswith('.xlsx'):
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                continue
            rows.append(['' if c is None else str(c).strip() for c in row])
    else:
        text = data.decode('utf-8-sig', errors='replace')
        delim = ';' if text.count(';') >= text.count(',') else ','
        for i, row in enumerate(csv.reader(io.StringIO(text), delimiter=delim)):
            if i == 0:
                continue
            rows.append([c.strip() for c in row])
    return [r + [''] * (len(COLUMNS) - len(r)) for r in rows if any(c for c in r)]


def _split(s):
    return [x.strip() for x in str(s).split(';') if x.strip()]


def validate_row(raw, version):
    """Валидация строки → (поля вопроса, список ошибок)."""
    errors = []
    raw = list(raw)[:len(COLUMNS)] + [''] * max(0, len(COLUMNS) - len(raw))
    t_raw, text, points_s, comp_code, options_s, correct_s, keywords_s, essay_mode_s, explanation = raw[:9]

    qtype = TYPE_ALIASES.get(t_raw.strip().lower())
    if not qtype:
        errors.append(f'Неизвестный тип вопроса: «{t_raw}»')
    if not text.strip():
        errors.append('Пустой текст вопроса')

    try:
        points = float((points_s or '1').replace(',', '.'))
        if points <= 0:
            errors.append('Баллы должны быть > 0')
    except ValueError:
        points = 1.0
        errors.append(f'Некорректные баллы: «{points_s}»')

    competency = None
    if comp_code.strip():
        competency = Competency.objects.filter(code__iexact=comp_code.strip()).first()
        if not competency:
            errors.append(f'Компетенция «{comp_code}» не найдена в справочнике')

    data = {}
    if qtype in ('single', 'multiple'):
        opts = _split(options_s)
        if len(opts) < 2:
            errors.append('Нужно минимум 2 варианта (через ;)')
        data['options'] = [{'id': i + 1, 'text': t} for i, t in enumerate(opts)]
        try:
            idx = [int(x.strip()) for x in str(correct_s).replace(',', ' ').split() if x.strip()]
        except ValueError:
            idx = []
            errors.append('Правильный ответ: номера вариантов (например 2 или 1,3)')
        if any(i < 1 or i > len(opts) for i in idx):
            errors.append('Номер правильного варианта вне диапазона')
        if qtype == 'single' and len(idx) != 1:
            errors.append('Для одиночного выбора — ровно один номер')
        if qtype == 'multiple' and not idx:
            errors.append('Для множественного выбора укажите номера через запятую')
        data['correct'] = idx
    elif qtype == 'tf':
        v = correct_s.strip().lower()
        if v in ('да', 'верно', 'true', '1', 'истина'):
            data['correct'] = True
        elif v in ('нет', 'неверно', 'false', '0', 'ложь'):
            data['correct'] = False
        else:
            errors.append('Для верно/неверно укажите: да/нет')
    elif qtype == 'short':
        refs = _split(correct_s)
        if not refs:
            errors.append('Укажите хотя бы один эталон ответа')
        data['references'] = refs
    elif qtype == 'numeric':
        try:
            if '±' in correct_s:
                val, tol = correct_s.split('±')
                data = {'value': float(val.replace(',', '.').strip()),
                        'tolerance': float(tol.replace(',', '.').strip())}
            else:
                data = {'value': float(correct_s.replace(',', '.')), 'tolerance': 0}
        except ValueError:
            errors.append('Числовой ответ: формат «3.14» или «3.14±0.01»')
    elif qtype == 'matching':
        pairs = []
        for item in _split(correct_s):
            if '::' not in item:
                errors.append(f'Пара без разделителя :: — «{item}»')
                continue
            left, right = item.split('::', 1)
            pairs.append({'left': left.strip(), 'right': right.strip()})
        if len(pairs) < 2:
            errors.append('Нужно минимум 2 пары «лево::право» через ;')
        data['pairs'] = pairs
    elif qtype == 'ordering':
        items = _split(correct_s)
        if len(items) < 2:
            errors.append('Нужно минимум 2 элемента в правильном порядке (через ;)')
        data['items'] = items
    elif qtype == 'essay':
        data['keywords'] = _split(keywords_s)
        data['reference'] = correct_s

    essay_mode = 'auto' if essay_mode_s.strip().lower() in ('авто', 'auto', 'автоматически') else 'manual'
    if qtype == 'essay' and essay_mode == 'auto' and not data.get('keywords'):
        errors.append('Для автопроверки эссе укажите ключевые слова')

    fields = dict(qtype=qtype, text=text.strip(), points=points, competency=competency,
                  data=data, essay_mode=essay_mode, explanation=explanation.strip())
    return fields, errors


def build_template():
    """XLSX-шаблон импорта с примерами всех 8 типов и инструкцией."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Вопросы'
    ws.append(COLUMNS)
    examples = [
        ['single', 'Столица России?', 1, 'УК-1', 'Москва;Париж;Берлин', '1', '', '', 'Москва — столица РФ'],
        ['multiple', 'Выберите чётные числа', 2, '', '2;3;4;5', '1,3', '', '', ''],
        ['tf', 'Земля вращается вокруг Солнца', 1, '', '', 'да', '', '', ''],
        ['short', 'Команда вывода в Python?', 1, '', '', 'print;print()', '', '', ''],
        ['numeric', 'Число π (два знака)', 1, '', '', '3.14±0.01', '', '', ''],
        ['matching', 'Соотнесите тип и значение', 2, '', '', 'int::целое;str::строка;float::дробное', '', '', ''],
        ['ordering', 'Этапы цикла разработки', 2, '', '', 'анализ;проектирование;кодирование;тестирование', '', '', ''],
        ['essay', 'Опишите назначение ООП', 3, 'ПК-1', '', 'Эталонный ответ для преподавателя',
         'инкапсуляция;наследование;полиморфизм', 'авто', ''],
    ]
    for row in examples:
        ws.append(row)
    widths = [18, 45, 8, 14, 35, 45, 35, 22, 30]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = w

    info = wb.create_sheet('Инструкция')
    info.append(['Колонка', 'Правило заполнения'])
    rules = [
        ('Тип вопроса', 'single / multiple / tf / short / numeric / matching / ordering / essay (или по-русски: '
                        'одиночный, множественный, верно/неверно, текст, число, соответствие, порядок, эссе)'),
        ('Текст вопроса', 'Обязательно'),
        ('Баллы', 'Число > 0; по умолчанию 1'),
        ('Компетенция', 'Код из справочника (УК-1, ОПК-2, ПК-3…); необязательно'),
        ('Варианты', 'Для single/multiple — через ; (минимум 2)'),
        ('Правильный ответ', 'single: номер варианта (1…N); multiple: номера через запятую (1,3); '
                             'tf: да/нет; short: эталоны через ;; numeric: 3.14 или 3.14±0.01; '
                             'matching: пары лево::право через ;; ordering: элементы в правильном порядке через ;; '
                             'essay: эталонный ответ (для преподавателя)'),
        ('Ключевые слова', 'Для эссе с автопроверкой — через ;'),
        ('Проверка эссе', 'авто (по ключевым словам) или ручная (преподавателем); по умолчанию ручная'),
        ('Пояснение', 'Необязательно; показывается студенту при разборе, если разрешено'),
    ]
    for r in rules:
        info.append(list(r))
    info.column_dimensions['A'].width = 22
    info.column_dimensions['B'].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
