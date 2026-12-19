# -*- coding: utf-8 -*-
"""Демо-данные по NFR-5 ТЗ 1.1: три дисциплины с нормативными часами, полный УМК."""
import io

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import (User, NormEntry, Discipline, UMKVersion, Enrollment, Competency, RPD,
                         Material, Question, Assessment, AssessmentQuestion, FOSItem, Attempt)
from core.services import grading
from core.services.exports import _register_fonts

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer


def make_pdf(title, sections):
    _register_fonts()
    font = 'DejaVu'
    st_t = ParagraphStyle('t', fontName='DejaVu-Bold', fontSize=17, spaceAfter=10)
    st_h = ParagraphStyle('h', fontName='DejaVu-Bold', fontSize=13, spaceBefore=12, spaceAfter=6)
    st_p = ParagraphStyle('p', fontName=font, fontSize=10.5, leading=15, spaceAfter=6)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm, title=title)
    story = [Paragraph(title, st_t), Spacer(1, 6)]
    for h, paragraphs in sections:
        story.append(Paragraph(h, st_h))
        for p in paragraphs:
            story.append(Paragraph(p, st_p))
    doc.build(story)
    return buf.getvalue()


def make_rpd_docx(disc, rpd, comps):
    doc = Document()
    doc.add_heading('Рабочая программа дисциплины', 0)
    doc.add_heading(disc.title, 1)
    doc.add_paragraph(f'Шифр: {disc.code} · {disc.department}')
    doc.add_paragraph(f'Вид программы: {rpd.get_program_type_display()} · форма контроля: {rpd.get_control_form_display()}')
    doc.add_heading('1. Аннотация', 1)
    doc.add_paragraph(rpd.annotation)
    doc.add_heading('2. Цель и задачи', 1)
    doc.add_paragraph('Цель: ' + rpd.goal)
    doc.add_paragraph('Задачи: ' + rpd.tasks)
    doc.add_heading('3. Трудоёмкость', 1)
    t = doc.add_table(rows=2, cols=6)
    t.style = 'Table Grid'
    headers = ['Всего, ч', 'Лекции', 'Практические', 'Лабораторные', 'СРС', 'Контроль']
    values = [rpd.total_hours, rpd.h_lecture, rpd.h_practice, rpd.h_lab, rpd.h_srs, rpd.h_control]
    for i, (h, v) in enumerate(zip(headers, values)):
        t.cell(0, i).text = h
        t.cell(1, i).text = str(v)
    doc.add_heading('4. Компетенции', 1)
    for c in comps:
        doc.add_paragraph(f'{c.code} — {c.text}')
    doc.add_heading('5. Место в образовательной программе', 1)
    doc.add_paragraph(rpd.place)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def correct_answer(q):
    d = q.data
    t = q.qtype
    if t == 'single':
        return d['correct'][0]
    if t == 'multiple':
        return list(d['correct'])
    if t == 'tf':
        return d['correct']
    if t == 'short':
        return d['references'][0]
    if t == 'numeric':
        return str(d['value'])
    if t == 'matching':
        return {p['left']: p['right'] for p in d['pairs']}
    if t == 'ordering':
        return list(d['items'])
    if t == 'essay':
        return 'Ответ: ' + ', '.join(d.get('keywords') or ['развёрнутый ответ']) + '. Подробное пояснение по теме вопроса.'
    return None


def run_attempt(student, assessment, wrong=None, essay_texts=None):
    attempt = grading.start_attempt(student, assessment)
    wrong = wrong or {}
    essay_texts = essay_texts or {}
    for entry in attempt.paper:
        q = Question.objects.get(pk=entry['qid'])
        if q.id in essay_texts:
            ans = essay_texts[q.id]
        elif q.id in wrong:
            ans = wrong[q.id]
        else:
            ans = correct_answer(q)
        grading.save_answer(attempt, q, ans)
    grading.finalize(attempt)
    return attempt


class Command(BaseCommand):
    help = 'Наполнение демо-данными (NFR-5). --fresh — пересоздать с нуля.'

    def add_arguments(self, parser):
        parser.add_argument('--fresh', action='store_true', help='Очистить БД перед наполнением')

    def handle(self, *args, **opts):
        if opts['fresh']:
            call_command('flush', interactive=False)
        elif User.objects.filter(username='teacher').exists():
            self.stdout.write(self.style.WARNING('Демо-данные уже есть. Используйте --fresh для пересоздания.'))
            return

        # --- Пользователи ---
        teacher = User.objects.create_user('teacher', 'teacher@example.com', 'teacher123',
                                           role=User.TEACHER, full_name='Иванова Мария Петровна',
                                           is_staff=True, is_superuser=True)
        s1 = User.objects.create_user('student1', 'student1@example.com', 'student123',
                                      role=User.STUDENT, full_name='Смирнов Алексей')
        s2 = User.objects.create_user('student2', 'student2@example.com', 'student123',
                                      role=User.STUDENT, full_name='Кузнецова Ольга')

        # --- Компетенции ---
        comps = {}
        for code, cat, text in [
            ('УК-1', 'UK', 'Способен осуществлять поиск, критический анализ и синтез информации, применять системный подход для решения поставленных задач'),
            ('УК-2', 'UK', 'Способен определять круг задач в рамках поставленной цели и выбирать оптимальные способы их решения'),
            ('УК-4', 'UK', 'Способен осуществлять деловую коммуникацию в устной и письменной формах'),
            ('ОПК-1', 'OPK', 'Способен использовать профессиональную документацию и нормативные источники в предметной области'),
            ('ОПК-2', 'OPK', 'Способен применять алгоритмы и структуры данных для решения прикладных задач'),
            ('ПК-1', 'PK', 'Способен разрабатывать программы на языке Python с использованием современных библиотек'),
            ('ПК-2', 'PK', 'Способен проектировать базы данных и писать запросы SQL'),
            ('ПК-3', 'PK', 'Способен применять математический аппарат для моделирования процессов'),
        ]:
            comps[code] = Competency.objects.create(code=code, category=cat, text=text)

        # --- Справочник норм (NORM-2) ---
        norm_rows = [
            ('Программирование на Python', 'ИТ', 'pk', 72, 24, 12, 24, 8, 4),
            ('Базы данных и SQL', 'ИТ', 'pk', 108, 32, 20, 36, 16, 4),
            ('Высшая математика', 'Математика', 'general', 144, 48, 64, 0, 28, 4),
            ('Веб-разработка на Django', 'ИТ', 'pk', 144, 40, 24, 56, 20, 4),
            ('Анализ данных в Excel', 'ИТ', 'pk', 72, 20, 32, 8, 8, 4),
            ('Основы информационной безопасности', 'ИТ', 'pk', 108, 36, 28, 24, 16, 4),
            ('Педагогика и психология обучения', 'Образование', 'pp', 256, 80, 96, 0, 72, 8),
            ('Деловой английский язык', 'Языки', 'general', 144, 40, 80, 0, 20, 4),
        ]
        norms = {}
        for name, area, pt, total, le, pr, la, sr, co in norm_rows:
            norms[name] = NormEntry.objects.create(
                name=name, area=area, program_type=pt, total_hours=total,
                h_lecture=le, h_practice=pr, h_lab=la, h_srs=sr, h_control=co,
                basis='Общепринятая практика ДПО; минимумы приказа Минобрнауки России от 24.03.2025 № 266 (ПК ≥ 16 ч, ПП ≥ 250 ч)',
                is_preset=True)

        # --- Дисциплины и версии ---
        def make_disc(title, code, dept, desc, norm_name, control, comp_codes, annotation, goal, tasks, place, zet=None):
            d = Discipline.objects.create(title=title, code=code, department=dept, description=desc, owner=teacher)
            v = UMKVersion.objects.create(discipline=d, academic_year='2026/2027', semester=1)
            n = norms[norm_name]
            rpd = RPD.objects.create(version=v, annotation=annotation, goal=goal, tasks=tasks, place=place,
                                     control_form=control, zet=zet)
            rpd.apply_norm(n)
            v.competencies.set([comps[c] for c in comp_codes])
            v.publish()
            rpd.file.save(f'RPD_{code}.docx', ContentFile(make_rpd_docx(d, rpd, v.competencies.all())), save=True)
            rpd.file_updated = timezone.now()
            rpd.save(update_fields=['file_updated'])
            return d, v, rpd

        d1, v1, rpd1 = make_disc(
            'Программирование на Python', 'ИТ.01', 'Кафедра информационных технологий',
            'Курс повышения квалификации: основы языка Python, структуры данных, функции, ООП и практика разработки.',
            'Программирование на Python', 'zachet_ocenka', ['УК-1', 'ОПК-2', 'ПК-1'],
            'Курс знакомит с языком Python и формирует навыки разработки прикладных программ.',
            'Сформировать умение писать программы на Python и применять их для решения прикладных задач.',
            'Освоить синтаксис; научиться работать со структурами данных; освоить функции и ООП; получить опыт отладки и тестирования.',
            'Базовый курс профессиональной подготовки ИТ-специалистов.', zet=2)
        d2, v2, rpd2 = make_disc(
            'Базы данных и SQL', 'ИТ.02', 'Кафедра информационных технологий',
            'Курс повышения квалификации: реляционная модель, проектирование БД, язык SQL.',
            'Базы данных и SQL', 'exam', ['УК-1', 'ПК-2'],
            'Курс по проектированию реляционных баз данных и написанию запросов SQL.',
            'Сформировать навыки проектирования БД и уверенного владения SQL.',
            'Изучить реляционную модель; освоить DDL и DML; научиться нормализации; получить опыт написания сложных запросов.',
            'Продолжение курса «Программирование на Python».', zet=3)
        d3, v3, rpd3 = make_disc(
            'Высшая математика', 'МТ.01', 'Кафедра высшей математики',
            'Общеобразовательный курс: пределы, производные, интегралы и их приложения.',
            'Высшая математика', 'exam', ['УК-1', 'ПК-3'],
            'Курс математического анализа для взрослых слушателей.',
            'Освоить базовый аппарат математического анализа.',
            'Изучить пределы и непрерывность; освоить дифференцирование; изучить интегралы; применять аппарат к прикладным задачам.',
            'Общеобразовательный модуль программ ДПО.', zet=4)

        # --- Материалы ---
        pdf1 = make_pdf('Сборник лекций: Программирование на Python', [
            ('Лекция 1. Введение в Python', [
                'Python — интерпретируемый язык программирования с динамической типизацией. Создан Гвидо ван Россумом в 1991 году.',
                'Основные сферы применения: веб-разработка, анализ данных, автоматизация, машинное обучение. Философия языка изложена в «Дзен Python» (import this).']),
            ('Лекция 2. Типы данных и переменные', [
                'Базовые типы: int, float, str, bool. Коллекции: list (изменяемый список), tuple (неизменяемый кортеж), dict (словарь), set (множество).',
                'Переменная создаётся присваиванием: x = 42. Тип можно узнать функцией type(x). Приведение типов: int(), str(), float().']),
            ('Лекция 3. Управляющие конструкции', [
                'Условный оператор if/elif/else, циклы for и while, операторы break и continue. Цикл for итерирует по коллекциям и range().',
                'Списковые включения (list comprehensions) — компактный способ построения списков: [x*x for x in range(10) if x % 2 == 0].']),
            ('Лекция 4. Функции', [
                'Функция объявляется def name(args): ... Возврат значения — return. Аргументы бывают позиционные, именованные, с значениями по умолчанию, *args и **kwargs.',
                'Области видимости: локальная и глобальная. Лямбда-функции: lambda x: x + 1. Функции — объекты первого класса.']),
            ('Лекция 5. Объектно-ориентированное программирование', [
                'Класс объявляется class Name: ... Конструктор — метод __init__. Принципы ООП: инкапсуляция, наследование, полиморфизм.',
                'Наследование позволяет переиспользовать код базового класса; полиморфизм — единообразно работать с объектами разных классов через общий интерфейс.']),
        ])
        m = Material(version=v1, title='Сборник лекций: Программирование на Python', kind='lectures',
                     topic='Модуль 1. Основы языка', description='Пять лекций: введение, типы данных, конструкции, функции, ООП.', order=1)
        m.file.save('lections_python.pdf', ContentFile(pdf1), save=True)

        doc = Document()
        doc.add_heading('Учебно-методическое пособие: практикум по Python', 0)
        doc.add_paragraph('Практические задания к курсу «Программирование на Python».')
        for i, task in enumerate([
            'Напишите программу подсчёта частоты слов в тексте (словарь).',
            'Реализуйте функцию проверки числа на простоту.',
            'Создайте класс «Книга» и класс «Библиотека» с методами добавления и поиска.',
            'Обработайте исключения при чтении файла и выведите понятное сообщение.',
        ], 1):
            doc.add_paragraph(f'Задание {i}. {task}')
        buf = io.BytesIO(); doc.save(buf)
        m = Material(version=v1, title='Практикум по Python (учебно-методическое пособие)', kind='manual',
                     topic='Модуль 2. Практика', description='Сборник практических заданий с методическими указаниями.', order=2)
        m.file.save('praktikum_python.docx', ContentFile(buf.getvalue()), save=True)

        Material.objects.create(version=v1, title='Видеолекции курса (внешний ресурс)', kind='other',
                                topic='Дополнительно', url='https://www.youtube.com/results?search_query=python+%D0%BB%D0%B5%D0%BA%D1%86%D0%B8%D0%B8',
                                description='Подборка видеолекций по Python на YouTube.', order=3)

        pdf2 = make_pdf('Конспект лекций: Базы данных и SQL', [
            ('Лекция 1. Реляционная модель', [
                'Данные хранятся в таблицах (отношениях). Строки — кортежи, столбцы — атрибуты. Ключи: первичный (PRIMARY KEY) и внешний (FOREIGN KEY).']),
            ('Лекция 2. Язык SQL', [
                'DDL: CREATE, ALTER, DROP. DML: SELECT, INSERT, UPDATE, DELETE. Выборка: SELECT столбцы FROM таблица WHERE условие ORDER BY столбец.',
                'Соединения: INNER JOIN, LEFT JOIN. Агрегаты: COUNT, SUM, AVG, MIN, MAX с GROUP BY и HAVING.']),
            ('Лекция 3. Нормализация', [
                'Нормальные формы 1НФ–3НФ устраняют избыточность и аномалии обновления. На практике проектируют до 3НФ, при необходимости — денормализация ради производительности.']),
        ])
        m = Material(version=v2, title='Конспект лекций: Базы данных и SQL', kind='lectures',
                     topic='Модуль 1. Реляционная модель и SQL', order=1)
        m.file.save('lections_sql.pdf', ContentFile(pdf2), save=True)
        Material.objects.create(version=v2, title='Интерактивный учебник SQL (внешний ресурс)', kind='other',
                                url='https://www.sqltutorial.org/', topic='Практика SQL', order=2)

        pdf3 = make_pdf('Сборник лекций: Высшая математика', [
            ('Лекция 1. Пределы', [
                'Предел функции описывает её поведение при стремлении аргумента к точке. Замечательный предел: sin(x)/x → 1 при x → 0.']),
            ('Лекция 2. Производная', [
                'Производная — скорость изменения функции. (x²)′ = 2x; в точке x = 3 значение производной равно 6. Правила: сумма, произведение, частное, цепное правило.']),
            ('Лекция 3. Интеграл', [
                'Неопределённый интеграл — множество первообразных; определённый интеграл — площадь под кривой. Формула Ньютона–Лейбница связывает их.']),
        ])
        m = Material(version=v3, title='Сборник лекций: Высшая математика', kind='lectures',
                     topic='Модуль 1. Математический анализ', order=1)
        m.file.save('lections_math.pdf', ContentFile(pdf3), save=True)

        # --- Банк вопросов D1: все 8 типов ---
        def q(version, qtype, text, data, points=1, comp=None, essay_mode='manual', explanation=''):
            return Question.objects.create(version=version, qtype=qtype, text=text, data=data,
                                           points=points, competency=comps.get(comp) if comp else None,
                                           essay_mode=essay_mode, explanation=explanation)

        q1 = q(v1, 'single', 'Какой из типов данных Python является изменяемым?',
               {'options': [{'id': 1, 'text': 'int'}, {'id': 2, 'text': 'list'}, {'id': 3, 'text': 'str'}, {'id': 4, 'text': 'tuple'}],
                'correct': [2]}, comp='ПК-1', explanation='list изменяем; int, str, tuple — нет.')
        q2 = q(v1, 'multiple', 'Выберите встроенные типы коллекций Python:',
               {'options': [{'id': 1, 'text': 'list'}, {'id': 2, 'text': 'dict'}, {'id': 3, 'text': 'array'}, {'id': 4, 'text': 'set'}, {'id': 5, 'text': 'tree'}],
                'correct': [1, 2, 4]}, points=2, comp='ПК-1')
        q3 = q(v1, 'tf', 'Python — компилируемый язык, программы выполняются без интерпретатора.',
               {'correct': False}, comp='ПК-1', explanation='Python исполняется интерпретатором (с компиляцией в байт-код).')
        q4 = q(v1, 'short', 'Какая встроенная функция возвращает длину списка?',
               {'references': ['len', 'len()']}, comp='ПК-1')
        q5 = q(v1, 'numeric', 'Чему равно 2 в степени 10?', {'value': 1024, 'tolerance': 0}, comp='ОПК-2')
        q6 = q(v1, 'matching', 'Соотнесите тип данных и пример значения:',
               {'pairs': [{'left': 'int', 'right': '42'}, {'left': 'str', 'right': '"текст"'},
                          {'left': 'float', 'right': '3.14'}, {'left': 'bool', 'right': 'True'}]}, points=2, comp='ПК-1')
        q7 = q(v1, 'ordering', 'Расположите этапы решения задачи в правильном порядке:',
               {'items': ['Анализ задачи', 'Проектирование алгоритма', 'Написание кода', 'Тестирование']}, points=2, comp='УК-1')
        q8 = q(v1, 'essay', 'Перечислите и кратко поясните основные принципы ООП.',
               {'keywords': ['инкапсуляция', 'наследование', 'полиморфизм'],
                'reference': 'Инкапсуляция — сокрытие данных; наследование — переиспользование; полиморфизм — единый интерфейс.'},
               points=3, comp='ПК-1', essay_mode='auto')
        q9 = q(v1, 'essay', 'Чем список отличается от кортежа? Приведите примеры использования каждого.',
               {'keywords': [], 'reference': 'Список изменяемый, кортеж неизменяемый; кортеж быстрее и может быть ключом словаря.'},
               points=3, comp='ПК-1', essay_mode='manual')

        a1 = Assessment.objects.create(version=v1, kind='test', title='Итоговый тест по Python',
                                       description='Проверка знаний по всем модулям курса: 8 типов вопросов.',
                                       time_limit_min=20, attempts_limit=2, pass_percent=55,
                                       shuffle=True, show_answers=True, is_open=True)
        for i, qq in enumerate([q1, q2, q3, q4, q5, q6, q7, q8]):
            AssessmentQuestion.objects.create(assessment=a1, question=qq, order=i)

        a2 = Assessment.objects.create(version=v1, kind='practice', title='Практика: ООП и структуры данных',
                                       description='Развёрнутые ответы: один проверяется автоматически по ключевым словам, второй — преподавателем.',
                                       time_limit_min=0, attempts_limit=3, pass_percent=55,
                                       shuffle=False, show_answers=False, is_open=True)
        for i, qq in enumerate([q8, q9]):
            AssessmentQuestion.objects.create(assessment=a2, question=qq, order=i)

        # --- ФОС D1 ---
        it1 = FOSItem.objects.create(version=v1, kind='exam',
                                     text='Объясните механизм обработки исключений в Python: try / except / else / finally.',
                                     reference_answer='try — защищённый блок; except — обработчик; else — если исключений не было; finally — выполняется всегда.',
                                     criteria='Полнота раскрытия всех четырёх блоков — 2 б.; пример кода — 1 б.')
        it1.competencies.set([comps['ПК-1']])
        it2 = FOSItem.objects.create(version=v1, kind='case',
                                     text='Кейс: спроектируйте набор классов для учёта книг в библиотеке (выдача, возврат, поиск).',
                                     reference_answer='Классы Book, Reader, Library; связи и методы; обоснование выбора.',
                                     criteria='Корректная декомпозиция — 2 б.; работоспособная схема методов — 2 б.')
        it2.competencies.set([comps['ПК-1'], comps['УК-2']])

        # --- D2 и D3: вопросы и тесты ---
        qd1 = q(v2, 'single', 'Какая команда SQL используется для выборки данных?',
                {'options': [{'id': 1, 'text': 'SELECT'}, {'id': 2, 'text': 'INSERT'}, {'id': 3, 'text': 'UPDATE'}, {'id': 4, 'text': 'DELETE'}],
                 'correct': [1]}, comp='ПК-2')
        qd2 = q(v2, 'short', 'Как называется подмножество SQL для определения структуры БД (аббревиатура)?',
                {'references': ['DDL']}, comp='ПК-2')
        a3 = Assessment.objects.create(version=v2, kind='test', title='Тест: основы SQL',
                                       time_limit_min=10, attempts_limit=2, pass_percent=55,
                                       shuffle=True, show_answers=True, is_open=True)
        for i, qq in enumerate([qd1, qd2]):
            AssessmentQuestion.objects.create(assessment=a3, question=qq, order=i)

        qm1 = q(v3, 'numeric', 'Чему равна производная функции x² в точке x = 3?',
                {'value': 6, 'tolerance': 0}, comp='ПК-3')
        qm2 = q(v3, 'single', 'Чему равен предел sin(x)/x при x → 0?',
                {'options': [{'id': 1, 'text': '0'}, {'id': 2, 'text': '1'}, {'id': 3, 'text': 'не существует'}],
                 'correct': [2]}, comp='ПК-3')
        a4 = Assessment.objects.create(version=v3, kind='test', title='Тест: пределы и производные',
                                       time_limit_min=15, attempts_limit=2, pass_percent=55,
                                       shuffle=True, show_answers=True, is_open=True)
        for i, qq in enumerate([qm1, qm2]):
            AssessmentQuestion.objects.create(assessment=a4, question=qq, order=i)

        # --- Зачисления ---
        for s, d in [(s1, d1), (s2, d1), (s1, d2), (s2, d3)]:
            Enrollment.objects.create(student=s, discipline=d)

        # --- Попытки для журнала и статистики ---
        run_attempt(s1, a1, wrong={q5.id: '1000'})                       # 12/13 ≈ 92.3% → 5
        run_attempt(s2, a1, wrong={q1.id: 1, q3.id: True, q6.id: {'int': '3.14'}})  # ≈ 69.2% → 3
        run_attempt(s1, a2, essay_texts={
            q8.id: 'Инкапсуляция скрывает данные, наследование переиспользует код, полиморфизм даёт единый интерфейс.',
            q9.id: 'Список изменяемый — подходит для накопления данных; кортеж неизменяемый — для фиксированных записей и ключей словаря.'})  # ожидает проверки
        at = run_attempt(s2, a2, essay_texts={
            q8.id: 'Инкапсуляция и наследование — основные принципы.',     # 2 из 3 ключей → 2.0
            q9.id: 'Список можно менять, кортеж нельзя.'})
        aa = at.answers.get(question=q9)
        aa.manual_score = 2.0
        aa.comment = 'Верно, но добавьте примеры использования и упомяните производительность.'
        aa.save()
        grading.finalize(at)                                            # 4/6 ≈ 66.7% → 3
        run_attempt(s1, a3)                                             # 100% → 5
        run_attempt(s2, a4, wrong={qm1.id: '5'})                        # 50% → 2

        self.stdout.write(self.style.SUCCESS(
            'Демо-данные созданы: teacher/teacher123, student1/student123, student2/student123; '
            '3 дисциплины с нормативными часами; справочник норм — 8 записей.'))
        for d in (d1, d2, d3):
            self.stdout.write(f'  {d.title}: код приглашения {d.invite_code}')
