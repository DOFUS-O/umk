# -*- coding: utf-8 -*-
"""Экспорт ФОС (DOCX/PDF), журнал (XLSX/CSV), статистика (FOS, GRADE)."""
import csv
import io
from pathlib import Path

from docx import Document
from docx.shared import Pt
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

from ..models import Attempt, AttemptAnswer, PROGRAM_TYPES, CONTROL_FORMS, QT_LABELS

FONT_DIR = Path(__file__).resolve().parent.parent / 'assets' / 'fonts'
_FONTS_OK = False


def _register_fonts():
    global _FONTS_OK
    if _FONTS_OK:
        return True
    try:
        pdfmetrics.registerFont(TTFont('DejaVu', str(FONT_DIR / 'DejaVuSans.ttf')))
        pdfmetrics.registerFont(TTFont('DejaVu-Bold', str(FONT_DIR / 'DejaVuSans-Bold.ttf')))
        _FONTS_OK = True
    except Exception:
        _FONTS_OK = False
    return _FONTS_OK


def hours_line(rpd):
    if not rpd:
        return '—'
    return (f'всего {rpd.total_hours} ч: лекции {rpd.h_lecture}, практические {rpd.h_practice}, '
            f'лабораторные {rpd.h_lab}, СРС {rpd.h_srs}, контроль {rpd.h_control}')


def correct_text(q):
    """Читабельный ключ правильного ответа для документов ФОС."""
    d = q.data or {}
    t = q.qtype
    if t in ('single', 'multiple'):
        opts = {o['id']: o['text'] for o in d.get('options') or []}
        return ', '.join(str(opts.get(i, i)) for i in d.get('correct') or [])
    if t == 'tf':
        return 'верно' if d.get('correct') else 'неверно'
    if t == 'short':
        return ' / '.join(d.get('references') or [])
    if t == 'numeric':
        tol = d.get('tolerance') or 0
        return f"{d.get('value')}" + (f' ± {tol}' if tol else '')
    if t == 'matching':
        return '; '.join(f"{p['left']} → {p['right']}" for p in d.get('pairs') or [])
    if t == 'ordering':
        return ' → '.join(d.get('items') or [])
    if t == 'essay':
        if q.essay_mode == 'auto':
            return 'ключевые слова: ' + ', '.join(d.get('keywords') or [])
        return 'проверяется преподавателем; эталон: ' + (d.get('reference') or '—')
    return '—'


def fos_blocks(version):
    """Единое содержание ФОС для DOCX и PDF (FOS-4)."""
    disc = version.discipline
    rpd = getattr(version, 'rpd', None)
    comps = list(version.competencies.all())
    assessments = list(version.assessments.all())
    items = list(version.fos_items.all())
    blocks = [('h1', '1. Паспорт ФОС')]
    passport = [
        ['Дисциплина', disc.title],
        ['Шифр / кафедра', f'{disc.code or "—"} / {disc.department or "—"}'],
        ['Учебный год, семестр', f'{version.academic_year}, семестр {version.semester}'],
        ['Вид программы', dict(PROGRAM_TYPES).get(rpd.program_type, '—') if rpd else '—'],
        ['Трудоёмкость', hours_line(rpd)],
        ['Форма контроля', dict(CONTROL_FORMS).get(rpd.control_form, '—') if rpd else '—'],
        ['Шкала оценивания', f'≥{version.t5}% — «5»; ≥{version.t4}% — «4»; ≥{version.t3}% — «3»; иначе «2»'],
    ]
    blocks.append(('table', passport, False))
    if comps:
        blocks.append(('p', 'Компетенции:'))
        blocks.append(('list', [f'{c.code} — {c.text}' for c in comps]))

    blocks.append(('h1', '2. Матрица «компетенции × оценочные средства»'))
    cols = assessments + items
    if comps and cols:
        header = ['Компетенция'] + [f'{a.get_kind_display()}: {a.title}' if hasattr(a, 'get_kind_display') and a in assessments
                                    else f'{a.get_kind_display()}: {a.text[:40]}' for a in cols]
        rows = [header]
        for c in comps:
            row = [c.code]
            for a in cols:
                if a in assessments:
                    hit = any(q.competency_id == c.id for q in a.ordered_questions())
                else:
                    hit = a.competencies.filter(id=c.id).exists()
                row.append('✓' if hit else '—')
            rows.append(row)
        blocks.append(('table', rows, True))
    else:
        blocks.append(('p', 'Матрица пуста: добавьте компетенции и привязки к вопросам/записям ФОС.'))

    blocks.append(('h1', '3. Оценочные материалы'))
    for a in assessments:
        blocks.append(('h2', f'{a.get_kind_display()} «{a.title}»'))
        rules = (f'Время: {a.time_limit_min or "не ограничено"} мин; попыток: {a.attempts_limit or "не ограничено"}; '
                 f'проходной балл: {a.pass_percent}%; максимум баллов: {a.max_points():g}')
        blocks.append(('p', rules))
        qs = a.ordered_questions()
        lines = []
        for i, q in enumerate(qs, 1):
            lines.append(f'{i}. [{QT_LABELS[q.qtype]}, {q.points:g} б.] {q.text}')
            if q.qtype in ('single', 'multiple'):
                lines.append('    Варианты: ' + '; '.join(o['text'] for o in q.data.get('options') or []))
            lines.append('    Правильный ответ: ' + correct_text(q))
            if q.competency:
                lines.append(f'    Компетенция: {q.competency.code}')
        blocks.append(('list', lines))
    if items:
        blocks.append(('h2', 'Экзаменационные вопросы, кейсы и задачи'))
        lines = []
        for i, it in enumerate(items, 1):
            lines.append(f'{i}. [{it.get_kind_display()}] {it.text}')
            if it.reference_answer:
                lines.append('    Эталон ответа: ' + it.reference_answer)
            if it.criteria:
                lines.append('    Критерии: ' + it.criteria)
            cc = ', '.join(c.code for c in it.competencies.all())
            if cc:
                lines.append('    Компетенции: ' + cc)
        blocks.append(('list', lines))

    blocks.append(('h1', '4. Критерии и шкала оценивания'))
    blocks.append(('table', [
        ['Процент выполнения', 'Оценка'],
        [f'{version.t5}–100%', 'отлично (5)'],
        [f'{version.t4}–{version.t5 - 1}%', 'хорошо (4)'],
        [f'{version.t3}–{version.t4 - 1}%', 'удовлетворительно (3)'],
        [f'0–{version.t3 - 1}%', 'неудовлетворительно (2)'],
    ], True))
    blocks.append(('p', 'Результат попытки — сумма баллов по вопросам, переведённая в проценты от максимума. '
                        'В зачёт идёт лучшая завершённая попытка. Эссе с ручной проверкой оценивается '
                        'преподавателем в диапазоне 0…максимум балла вопроса с комментарием.'))
    return blocks


def fos_docx(version):
    doc = Document()
    style = doc.styles['Normal']
    style.font.name = 'Times New Roman'
    style.font.size = Pt(11)
    doc.add_heading('Фонд оценочных средств', 0)
    doc.add_paragraph(f'Дисциплина: {version.discipline.title}')
    doc.add_paragraph(f'Версия УМК: {version.academic_year}, семестр {version.semester}')
    for block in fos_blocks(version):
        kind = block[0]
        if kind == 'h1':
            doc.add_heading(block[1], 1)
        elif kind == 'h2':
            doc.add_heading(block[1], 2)
        elif kind == 'p':
            doc.add_paragraph(block[1])
        elif kind == 'list':
            for line in block[1]:
                doc.add_paragraph(line)
        elif kind == 'table':
            rows, has_header = block[1], block[2]
            table = doc.add_table(rows=len(rows), cols=len(rows[0]))
            table.style = 'Table Grid'
            for i, row in enumerate(rows):
                for j, val in enumerate(row):
                    table.cell(i, j).text = str(val)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def _esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def fos_pdf(version):
    _register_fonts()
    font = 'DejaVu' if _FONTS_OK else 'Helvetica'
    bold = 'DejaVu-Bold' if _FONTS_OK else 'Helvetica-Bold'
    st_h1 = ParagraphStyle('h1', fontName=bold, fontSize=13, spaceBefore=12, spaceAfter=6)
    st_h2 = ParagraphStyle('h2', fontName=bold, fontSize=11, spaceBefore=8, spaceAfter=4)
    st_p = ParagraphStyle('p', fontName=font, fontSize=9.5, leading=13, spaceAfter=4)
    st_title = ParagraphStyle('t', fontName=bold, fontSize=16, spaceAfter=8)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title=f'ФОС — {version.discipline.title}')
    story = [Paragraph('Фонд оценочных средств', st_title),
             Paragraph(_esc(f'Дисциплина: {version.discipline.title}'), st_p),
             Paragraph(_esc(f'Версия УМК: {version.academic_year}, семестр {version.semester}'), st_p),
             Spacer(1, 4)]
    for block in fos_blocks(version):
        kind = block[0]
        if kind == 'h1':
            story.append(Paragraph(_esc(block[1]), st_h1))
        elif kind == 'h2':
            story.append(Paragraph(_esc(block[1]), st_h2))
        elif kind == 'p':
            story.append(Paragraph(_esc(block[1]), st_p))
        elif kind == 'list':
            for line in block[1]:
                story.append(Paragraph(_esc(line).replace('    ', '&nbsp;&nbsp;&nbsp;&nbsp;'), st_p))
        elif kind == 'table':
            rows, has_header = block[1], block[2]
            data = [[Paragraph(_esc(c), st_p) for c in row] for row in rows]
            ncols = len(rows[0])
            avail = A4[0] - 33 * mm
            t = Table(data, colWidths=[avail / ncols] * ncols, repeatRows=1 if has_header else 0)
            style = [('GRID', (0, 0), (-1, -1), 0.4, colors.grey),
                     ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                     ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4)]
            if has_header:
                style.append(('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e8edf5')))
            t.setStyle(TableStyle(style))
            story.append(t)
            story.append(Spacer(1, 6))
    doc.build(story)
    buf.seek(0)
    return buf


# ---------- Журнал и статистика (GRADE-2, GRADE-3) ----------

def journal_data(discipline):
    version = discipline.published_version() or discipline.active_version()
    if not version:
        return None
    assessments = list(version.assessments.all())
    students = [e.student for e in discipline.enrollments.select_related('student').order_by('student__full_name')]
    rows = []
    for s in students:
        cells = []
        percents = []
        for a in assessments:
            atts = Attempt.objects.filter(student=s, assessment=a)
            best = atts.filter(status=Attempt.FINISHED).order_by('-percent').first()
            pending = atts.filter(status=Attempt.PENDING).exists()
            cells.append({'count': atts.count(), 'percent': best.percent if best else None,
                          'grade': best.grade if best else None, 'pending': pending})
            if best:
                percents.append(best.percent)
        avg = round(sum(percents) / len(percents), 1) if percents else None
        rows.append({'student': s, 'cells': cells, 'avg': avg})
    return {'version': version, 'assessments': assessments, 'rows': rows}


def journal_xlsx(discipline):
    jd = journal_data(discipline)
    wb = Workbook()
    ws = wb.active
    ws.title = 'Журнал'
    header = ['Студент'] + [f'{a.get_kind_display()}: {a.title}' for a in jd['assessments']] + ['Средний %']
    ws.append(header)
    for cell in ws[1]:
        cell.font = cell.font.copy(bold=True)
    for row in jd['rows']:
        line = [row['student'].display_name()]
        for c in row['cells']:
            if c['percent'] is not None:
                line.append(f"{c['percent']}% (оценка {c['grade']}, попыток {c['count']})")
            elif c['pending']:
                line.append(f'ожидает проверки (попыток {c["count"]})')
            else:
                line.append('—')
        line.append(row['avg'] if row['avg'] is not None else '—')
        ws.append(line)
    ws.column_dimensions['A'].width = 30
    for i in range(2, len(header) + 1):
        ws.column_dimensions[chr(64 + i)].width = 32
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def journal_csv(discipline):
    jd = journal_data(discipline)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';')
    w.writerow(['Студент'] + [f'{a.get_kind_display()}: {a.title}' for a in jd['assessments']] + ['Средний %'])
    for row in jd['rows']:
        line = [row['student'].display_name()]
        for c in row['cells']:
            line.append(f"{c['percent']}% (оценка {c['grade']})" if c['percent'] is not None
                        else ('ожидает проверки' if c['pending'] else '—'))
        line.append(row['avg'] if row['avg'] is not None else '—')
        w.writerow(line)
    return io.BytesIO(buf.getvalue().encode('utf-8-sig'))


def assessment_stats(assessment):
    atts = Attempt.objects.filter(assessment=assessment)
    finished = atts.filter(status=Attempt.FINISHED)
    n = finished.count()
    avg = round(sum(a.percent for a in finished) / n, 1) if n else None
    passed = finished.filter(passed=True).count()
    qstats = []
    for q in assessment.ordered_questions():
        full = 0
        if n:
            answers = AttemptAnswer.objects.filter(attempt__in=finished, question=q)
            for aa in answers:
                sc = aa.manual_score if q.needs_manual_review() else aa.auto_score
                if sc is not None and sc >= q.points - 1e-9:
                    full += 1
        qstats.append({'question': q, 'full': full,
                       'rate': round(full / n * 100) if n else None})
    return {'total': atts.count(), 'finished': n, 'pending': atts.filter(status=Attempt.PENDING).count(),
            'students': finished.values('student').distinct().count(),
            'avg': avg, 'pass_rate': round(passed / n * 100) if n else None, 'questions': qstats}
