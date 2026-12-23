# -*- coding: utf-8 -*-
"""Кабинет студента: дисциплины по коду, прохождение тестов/практик, результаты."""
import json

from django.contrib import messages
from django.http import JsonResponse, Http404
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from ..decorators import student_required
from ..models import Discipline, Enrollment, Assessment, Attempt, Question, QT_LABELS
from ..security import answer_within_limits, sanitize_text, MAX_TEXT_LEN, MAX_SHORT_LEN
from ..services import grading
from ..services.exports import correct_text


def _ratelimited(request, exception=None):
    from django.http import HttpResponse
    return HttpResponse('Слишком много попыток. Повторите через минуту.', status=429)


def _enrolled_disc(request, pk):
    # DISC-6: удалённые (корзина) и архивные дисциплины студенту недоступны
    disc = get_object_or_404(Discipline.objects.alive(), pk=pk, is_archived=False)
    if not Enrollment.objects.filter(student=request.user, discipline=disc).exists():
        raise Http404('Вы не зачислены на эту дисциплину')
    return disc


def answer_text(q, answer):
    if answer is None or answer == '' or answer == [] or answer == {}:
        return '—'
    d = q.data or {}
    if q.qtype in ('single', 'multiple'):
        opts = {o['id']: o['text'] for o in d.get('options') or []}
        ids = answer if isinstance(answer, list) else [answer]
        return ', '.join(str(opts.get(i, i)) for i in ids)
    if q.qtype == 'tf':
        return 'верно' if answer else 'неверно'
    if q.qtype == 'matching':
        return '; '.join(f'{k} → {v}' for k, v in dict(answer).items())
    if q.qtype == 'ordering':
        return ' → '.join(map(str, answer))
    return str(answer)


@student_required
def home(request):
    enrollments = (Enrollment.objects.filter(student=request.user)
                   .select_related('discipline').order_by('-joined_at'))
    return render(request, 'student/home.html', {'enrollments': enrollments})


@student_required
@never_cache
@ratelimit(key='user', rate='10/m', method=['POST'], block=True)
@require_POST
def join(request):
    code = (request.POST.get('code') or '').strip().upper()
    # DISC-6: код удалённой дисциплины (в корзине) не принимает заявлений
    disc = Discipline.objects.alive().filter(invite_code=code, is_archived=False).first()
    if not disc:
        messages.error(request, 'Дисциплина с таким кодом не найдена. Проверьте код у преподавателя.')
    else:
        _, created = Enrollment.objects.get_or_create(student=request.user, discipline=disc)
        messages.success(request, f'Вы присоединились к дисциплине «{disc.title}»' if created
                         else 'Вы уже зачислены на эту дисциплину')
    return redirect('s_home')


@student_required
def disc_view(request, pk):
    disc = _enrolled_disc(request, pk)
    v = disc.published_version()
    items = []
    if v:
        for a in v.assessments.filter(is_open=True):
            atts = Attempt.objects.filter(student=request.user, assessment=a)
            best = grading.best_attempt(request.user, a)
            used = atts.count()
            left = None if a.attempts_limit == 0 else max(0, a.attempts_limit - used)
            in_progress = atts.filter(status=Attempt.IN_PROGRESS).first()
            items.append({'a': a, 'best': best, 'used': used, 'left': left,
                          'in_progress': in_progress,
                          'pending': atts.filter(status=Attempt.PENDING).exists()})
    return render(request, 'student/disc.html',
                  {'disc': disc, 'v': v, 'rpd': getattr(v, 'rpd', None) if v else None,
                   'materials': v.materials.all() if v else [], 'items': items})


@student_required
@require_POST
def start(request, aid):
    a = get_object_or_404(Assessment, pk=aid, is_open=True, version__status='published')
    disc = a.version.discipline
    _enrolled_disc(request, disc.pk)
    existing = Attempt.objects.filter(student=request.user, assessment=a, status=Attempt.IN_PROGRESS).first()
    if existing:
        if existing.is_expired():
            grading.finalize(existing)
            messages.info(request, 'Время прошлой попытки истекло — она завершена автоматически.')
            return redirect('s_result', attempt_id=existing.pk)
        return redirect('s_take', attempt_id=existing.pk)
    used = Attempt.objects.filter(student=request.user, assessment=a).count()
    if a.attempts_limit and used >= a.attempts_limit:
        messages.error(request, 'Лимит попыток исчерпан (TEST-4).')
        return redirect('s_disc', pk=disc.pk)
    # Демон (seed_demo): если для теста задан эталонный ответ (assessment.demo_answers),
    # заполняем им все автосохраняемые вопросы — так у демо-студента виден полный цикл
    # TEST-5…TEST-8 (таймер, автосохранение, автопроверка 100%, разбор) без ручной отправки.
    attempt = grading.start_attempt(request.user, a)
    demo_answers = (a.version.demo_answers or {}).get(str(a.pk)) if hasattr(a.version, 'demo_answers') else None
    if demo_answers:
        for entry in attempt.paper:
            q = a.questions.filter(pk=entry['qid']).first()
            if q is not None and q.qtype in demo_answers:
                grading.save_answer(attempt, q, demo_answers[q.qtype])
    return redirect('s_take', attempt_id=attempt.pk)


@student_required
def take(request, attempt_id):
    attempt = get_object_or_404(Attempt, pk=attempt_id, student=request.user)
    if attempt.status != Attempt.IN_PROGRESS:
        return redirect('s_result', attempt_id=attempt.pk)
    if attempt.is_expired():
        grading.finalize(attempt)
        messages.info(request, 'Время истекло — попытка завершена автоматически (TEST-5).')
        return redirect('s_result', attempt_id=attempt.pk)
    qmap = {q.id: q for q in attempt.assessment.questions.all()}
    answers = {aa.question_id: aa.answer for aa in attempt.answers.all()}
    items = []
    for entry in attempt.paper:
        q = qmap.get(entry['qid'])
        if not q:
            continue
        saved = answers.get(q.id)
        opts = rows = positions = None
        if q.qtype in ('single', 'multiple'):
            omap = {o['id']: o['text'] for o in q.data.get('options') or []}
            opts = [{'id': i, 'text': omap.get(i, '')} for i in (entry['opts'] or list(omap))]
        elif q.qtype == 'matching':
            opts = entry['opts'] or [p['right'] for p in q.data.get('pairs') or []]
            smap = saved if isinstance(saved, dict) else {}
            rows = [{'left': p['left'], 'selected': smap.get(p['left'], '')}
                    for p in q.data.get('pairs') or []]
        elif q.qtype == 'ordering':
            items_list = q.data.get('items') or []
            positions = list(range(1, len(items_list) + 1))
            slist = saved if isinstance(saved, list) else []
            rows = [{'item': it, 'pos': (slist.index(it) + 1) if it in slist else ''}
                    for it in items_list]
        items.append({'q': q, 'opts': opts, 'rows': rows, 'positions': positions,
                      'saved': saved, 'label': QT_LABELS[q.qtype],
                      'saved_list': saved if isinstance(saved, list) else []})
    return render(request, 'student/take.html',
                  {'attempt': attempt, 'a': attempt.assessment,
                   'disc': attempt.assessment.version.discipline,
                   'items': items, 'seconds_left': attempt.seconds_left()})


@student_required
@require_POST
def save(request, attempt_id):
    attempt = get_object_or_404(Attempt, pk=attempt_id, student=request.user)
    if attempt.status != Attempt.IN_PROGRESS:
        return JsonResponse({'ok': False, 'finished': True})
    # SEC-SIZE: ограничение размера тела POST (защита от DoS огромными автосохранениями)
    content_length = request.META.get('CONTENT_LENGTH')
    try:
        content_length = int(content_length) if content_length else 0
    except (TypeError, ValueError):
        content_length = 0
    if content_length and content_length > 64 * 1024:
        return JsonResponse({'ok': False, 'error': 'payload too large'}, status=413)
    try:
        payload = json.loads(request.body.decode('utf-8'))
        qid = int(payload.get('qid'))
    except (ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({'ok': False, 'error': 'bad request'}, status=400)
    if qid not in [e['qid'] for e in attempt.paper]:
        return JsonResponse({'ok': False, 'error': 'unknown question'}, status=400)
    answer = payload.get('answer')
    # SEC-SIZE / SEC-XSS: размер ответа + очистка строк от HTML
    if not answer_within_limits(answer):
        return JsonResponse({'ok': False, 'error': 'answer too large'}, status=413)
    answer = _sanitize_answer(answer)
    q = Question.objects.get(pk=qid)
    grading.save_answer(attempt, q, answer)
    if attempt.is_expired():
        grading.finalize(attempt)
        return JsonResponse({'ok': True, 'finished': True})
    return JsonResponse({'ok': True, 'finished': False, 'seconds_left': attempt.seconds_left()})


def _sanitize_answer(answer):
    """SEC-XSS/SEC-SIZE: очистка строковых значений ответа студента."""
    if isinstance(answer, str):
        return sanitize_text(answer, MAX_TEXT_LEN)
    if isinstance(answer, list):
        return [_sanitize_answer(x) for x in answer[:200]]
    if isinstance(answer, dict):
        return {str(k)[:200]: _sanitize_answer(v) for k, v in list(answer.items())[:200]}
    return answer


@student_required
@require_POST
def submit(request, attempt_id):
    attempt = get_object_or_404(Attempt, pk=attempt_id, student=request.user)
    if attempt.status == Attempt.IN_PROGRESS:
        grading.finalize(attempt)
        if attempt.status == Attempt.PENDING:
            messages.info(request, 'Работа отправлена. Развёрнутые ответы проверит преподаватель (TEST-6).')
        else:
            messages.success(request, 'Попытка завершена, результат рассчитан.')
    return redirect('s_result', attempt_id=attempt.pk)


@student_required
def result(request, attempt_id):
    attempt = get_object_or_404(Attempt, pk=attempt_id, student=request.user)
    if attempt.status == Attempt.IN_PROGRESS:
        if attempt.is_expired():
            grading.finalize(attempt)
        else:
            return redirect('s_take', attempt_id=attempt.pk)
    a = attempt.assessment
    used = Attempt.objects.filter(student=request.user, assessment=a).count()
    left = None if a.attempts_limit == 0 else max(0, a.attempts_limit - used)
    review = None
    if attempt.status == Attempt.FINISHED and a.show_answers:
        qmap = {q.id: q for q in a.questions.all()}
        amap = {aa.question_id: aa for aa in attempt.answers.all()}
        review = []
        for entry in attempt.paper:
            q = qmap.get(entry['qid'])
            if not q:
                continue
            aa = amap.get(q.id)
            review.append({'q': q, 'label': QT_LABELS[q.qtype],
                           'given': answer_text(q, aa.answer if aa else None),
                           'correct': correct_text(q),
                           'score': aa.final_score() if aa else 0,
                           'comment': aa.comment if aa else '',
                           'explanation': q.explanation})
    return render(request, 'student/result.html',
                  {'attempt': attempt, 'a': a, 'disc': a.version.discipline,
                   'review': review, 'left': left})


@student_required
def progress(request, pk):
    disc = _enrolled_disc(request, pk)
    v = disc.published_version()
    rows = []
    if v:
        for a in v.assessments.all():
            atts = Attempt.objects.filter(student=request.user, assessment=a).order_by('started_at')
            rows.append({'a': a, 'attempts': atts, 'best': grading.best_attempt(request.user, a)})
    return render(request, 'student/progress.html', {'disc': disc, 'rows': rows})
