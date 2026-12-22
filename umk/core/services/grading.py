# -*- coding: utf-8 -*-
"""Движок оценивания: вариант, автопроверка, завершение попытки (TEST-1…TEST-7)."""
import hashlib
import random

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import Attempt, AttemptAnswer


def _norm(s):
    # Нормализация для автопроверки коротких ответов/ключевых слов: регистр,
    # «ё»→«е», а также обрамляющие кавычки и точки в конце (ответ `"текст"`
    # или `len()` засчитывается наравне с эталоном).
    s = str(s or '').strip().lower().replace('ё', 'е')
    s = s.strip('\'"“”«» \t')
    while s.endswith('.') and not s.endswith('..'):
        s = s[:-1].rstrip()
    return s


def _deterministic_shuffle(seq, seed):
    """Перемешивание с детерминированным зерном.

    Вариант (порядок вопросов и опций) уже зафиксирован в attempt.paper, поэтому
    перемешивание должно быть воспроизводимым: один и тот же студент + тест +
    попытка всегда дают один и тот же вариант (стабильны и автосохранение по
    qid, и поведение смоук-теста). Секретный ключ сессии здесь не используется —
    порядок вопросов не является механизмом безопасности (правильные ответы
    хранятся в Question.data и в варианте не дублируются).
    """
    rng = random.Random(seed)
    lst = list(seq)
    rng.shuffle(lst)
    return lst


def grade_answer(question, answer):
    """Автопроверка. Возвращает баллы (float) или None для эссе с ручной проверкой."""
    q = question
    d = q.data or {}
    if q.qtype == 'essay' and q.essay_mode == 'manual':
        return None
    empty = answer is None or answer == '' or answer == [] or answer == {}
    if empty:
        return 0.0
    try:
        if q.qtype == 'single':
            correct = (d.get('correct') or [None])[0]
            return float(q.points) if answer == correct else 0.0
        if q.qtype == 'multiple':
            return float(q.points) if set(answer) == set(d.get('correct') or []) else 0.0
        if q.qtype == 'tf':
            return float(q.points) if bool(answer) == bool(d.get('correct')) else 0.0
        if q.qtype == 'short':
            refs = [_norm(r) for r in d.get('references') or []]
            return float(q.points) if _norm(answer) in refs else 0.0
        if q.qtype == 'numeric':
            val = float(str(answer).replace(',', '.'))
            target = float(d.get('value', 0))
            tol = float(d.get('tolerance', 0) or 0)
            return float(q.points) if abs(val - target) <= tol + 1e-9 else 0.0
        if q.qtype == 'matching':
            correct = {p['left']: p['right'] for p in d.get('pairs') or []}
            return float(q.points) if dict(answer) == correct else 0.0
        if q.qtype == 'ordering':
            return float(q.points) if list(answer) == list(d.get('items') or []) else 0.0
        if q.qtype == 'essay':  # авто по ключевым словам
            kws = d.get('keywords') or []
            text = _norm(answer)
            if not kws:
                return float(q.points) if text else 0.0
            found = sum(1 for k in kws if _norm(k) in text)
            return round(q.points * found / len(kws), 2)
    except (TypeError, ValueError, KeyError):
        return 0.0
    return 0.0


def build_paper(assessment, seed=None):
    """Вариант попытки: порядок вопросов и перемешанные варианты ответов.

    `seed` задаёт детерминированное перемешивание (см. _deterministic_shuffle);
    без него используется обычный ГПСЧ.
    """
    questions = list(assessment.ordered_questions())
    if assessment.shuffle:
        questions = (_deterministic_shuffle(questions, seed) if seed is not None
                     else random.sample(questions, len(questions)))
    paper = []
    for idx, q in enumerate(questions):
        opts = None
        d = q.data or {}
        if q.qtype in ('single', 'multiple'):
            opts = [o['id'] for o in d.get('options') or []]
        elif q.qtype == 'matching':
            opts = [p['right'] for p in d.get('pairs') or []]
        elif q.qtype == 'ordering':
            opts = list(d.get('items') or [])
        if opts and assessment.shuffle:
            if seed is not None:
                opts = _deterministic_shuffle(opts, f'{seed}:q{idx}')
            else:
                random.shuffle(opts)
        paper.append({'qid': q.id, 'opts': opts})
    return paper


def start_attempt(student, assessment):
    # Уникальный частичный индекс uniq_inprogress_attempt (уровень БД) гарантирует,
    # что при гонке двух параллельных стартов победит только одна попытка.
    used = Attempt.objects.filter(student=student, assessment=assessment).count()
    seed = hashlib.sha256(f'{student.pk}:{assessment.pk}:{used}'.encode()).hexdigest()
    try:
        with transaction.atomic():
            attempt = Attempt.objects.create(
                student=student, assessment=assessment, version=assessment.version,
                paper=build_paper(assessment, seed=seed),
                deadline=(timezone.now() + timezone.timedelta(minutes=assessment.time_limit_min)
                          if assessment.time_limit_min else None),
                max_points=assessment.max_points(),
            )
    except IntegrityError:
        attempt = (Attempt.objects
                   .filter(student=student, assessment=assessment, status=Attempt.IN_PROGRESS)
                   .first())
        if attempt is None:
            raise
    return attempt


def save_answer(attempt, question, answer):
    aa, _ = AttemptAnswer.objects.update_or_create(
        attempt=attempt, question=question,
        defaults={'answer': answer, 'auto_score': grade_answer(question, answer)},
    )
    return aa


def finalize(attempt):
    """Итог попытки: автобаллы сразу, эссе с ручной проверкой — после проверки."""
    answers = {a.question_id: a for a in attempt.answers.select_related('question')}
    questions = attempt.assessment.ordered_questions()
    total = 0.0
    max_points = 0.0
    pending = False
    for q in questions:
        max_points += q.points
        aa = answers.get(q.id)
        if q.needs_manual_review():
            if aa is None or aa.manual_score is None:
                pending = True
            else:
                total += aa.manual_score
        else:
            score = grade_answer(q, aa.answer if aa else None)
            if aa:
                aa.auto_score = score
                aa.save(update_fields=['auto_score'])
            total += score or 0.0
    attempt.max_points = max_points
    if pending:
        attempt.status = Attempt.PENDING
        attempt.score = round(total, 2)
        attempt.percent = None
        attempt.grade = None
        attempt.passed = None
    else:
        attempt.status = Attempt.FINISHED
        attempt.finished_at = timezone.now()
        attempt.score = round(total, 2)
        attempt.percent = round(total / max_points * 100, 1) if max_points else 0.0
        attempt.grade = attempt.version.grade_for(attempt.percent) if attempt.version else None
        attempt.passed = attempt.percent >= attempt.assessment.pass_percent
    attempt.save()
    return attempt


def best_attempt(student, assessment):
    return (Attempt.objects.filter(student=student, assessment=assessment, status=Attempt.FINISHED)
            .order_by('-percent').first())
