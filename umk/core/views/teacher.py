# -*- coding: utf-8 -*-
"""Кабинет преподавателя: дисциплины, УМК, нормы, РПД, материалы, тесты, ФОС, журнал."""
import json

from django.contrib import messages
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.db import transaction
from django.db.utils import IntegrityError
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..decorators import teacher_required
from ..forms import (DisciplineForm, VersionForm, NormEntryForm, CalculatorForm, RPDForm,
                     MaterialForm, AssessmentForm, FOSItemForm, CompetencyForm, ImportForm, QuestionForm)
from ..models import (Discipline, UMKVersion, NormEntry, RPD, Material, Question, Assessment,
                      AssessmentQuestion, FOSItem, Competency, Attempt, AttemptAnswer, Enrollment)
from ..services import grading, norms, imports, exports
from ..security import sanitize_text, MAX_SHORT_LEN

TABS = [('umk', 'УМК и РПД'), ('materials', 'Материалы'), ('assessments', 'Тесты и практики'),
        ('fos', 'ФОС'), ('students', 'Студенты'), ('journal', 'Журнал и статистика')]


def _disc(request, pk):
    # DISC-6: дисциплины в корзине недоступны (404) до восстановления
    return get_object_or_404(Discipline.objects.alive(), pk=pk, owner=request.user)


def _version(request, vid):
    return get_object_or_404(UMKVersion, pk=vid, discipline__owner=request.user)


def _active(disc):
    v = disc.active_version()
    if not v:
        raise Http404('У дисциплины нет версии УМК')
    return v


def _ctx(disc, tab, **extra):
    ctx = {'disc': disc, 'version': disc.active_version(), 'tabs': TABS, 'tab': tab}
    ctx.update(extra)
    return ctx


@teacher_required
def dashboard(request):
    discs = Discipline.objects.alive().filter(owner=request.user)
    trash = Discipline.objects.trash().filter(owner=request.user)
    pending = Attempt.objects.filter(status=Attempt.PENDING,
                                     assessment__version__discipline__owner=request.user).count()
    return render(request, 'teacher/dashboard.html',
                  {'discs': discs, 'trash': trash, 'pending': pending,
                   'norms_count': NormEntry.objects.count()})


@teacher_required
def disc_new(request):
    form = DisciplineForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        disc = form.save(commit=False)
        disc.owner = request.user
        disc.save()
        v = UMKVersion.objects.create(discipline=disc)
        RPD.objects.create(version=v)
        messages.success(request, 'Дисциплина создана. Заполните РПД и часы (справочник норм или калькулятор).')
        return redirect('t_disc', pk=disc.pk)
    return render(request, 'teacher/disc_form.html', {'form': form, 'title': 'Новая дисциплина'})


@teacher_required
def disc_edit(request, pk):
    disc = _disc(request, pk)
    form = DisciplineForm(request.POST or None, instance=disc)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Дисциплина обновлена')
        return redirect('t_disc', pk=disc.pk)
    return render(request, 'teacher/disc_form.html', {'form': form, 'title': 'Редактирование дисциплины', 'disc': disc})


@teacher_required
@require_POST
def disc_delete(request, pk):
    """DISC-6: удаление только через корзину с подтверждением вводом названия.

    Мгновенное физическое удаление опасно (случайный клик каскадно стирает
    версии, тесты и результаты). Дисциплина с результатами студентов
    дополнительно помечается архивной; полное удаление возможно лишь из
    корзины на дашборде (также с вводом названия).
    """
    disc = _disc(request, pk)
    confirm = (request.POST.get('confirm_title') or '').strip()
    if confirm != disc.title.strip():
        messages.error(request, 'Для удаления введите точное название дисциплины — '
                                'изменения не сохранены (DISC-6).')
        return redirect('t_disc', pk=disc.pk)
    with transaction.atomic():
        if disc.has_results():
            disc.is_archived = True
            disc.save(update_fields=['is_archived'])
        disc.soft_delete()
    messages.success(request, f'Дисциплина «{disc.title}» помещена в корзину. '
                              'Восстановить или удалить безвозвратно можно на главной странице.')
    return redirect('t_dashboard')


@teacher_required
@require_POST
def disc_restore(request, pk):
    disc = get_object_or_404(Discipline, pk=pk, owner=request.user)
    if not disc.deleted_at:
        messages.info(request, 'Дисциплина уже восстановлена')
    else:
        disc.restore()
        messages.success(request, f'Дисциплина «{disc.title}» восстановлена из корзины, '
                                  'код приглашения перегенерирован')
    return redirect('t_dashboard')


@teacher_required
@require_POST
def disc_purge(request, pk):
    """Безвозвратное удаление — только из корзины и только с вводом названия."""
    disc = get_object_or_404(Discipline, pk=pk, owner=request.user)
    if not disc.deleted_at:
        messages.error(request, 'Сначала поместите дисциплину в корзину')
        return redirect('t_dashboard')
    confirm = (request.POST.get('confirm_title') or '').strip()
    if confirm != disc.title.strip():
        messages.error(request, 'Для безвозвратного удаления введите точное название дисциплины.')
        return redirect('t_dashboard')
    title = disc.title
    disc.purge()
    messages.success(request, f'Дисциплина «{title}» удалена безвозвратно вместе со всеми данными')
    return redirect('t_dashboard')


@teacher_required
def disc_umk(request, pk):
    disc = _disc(request, pk)
    v = disc.active_version()
    rpd = getattr(v, 'rpd', None) if v else None
    return render(request, 'teacher/tab_umk.html', _ctx(
        disc, 'umk', rpd=rpd, versions=disc.versions.all(),
        norms=NormEntry.objects.filter(is_archived=False), hours_warning=norms.min_hours_warning(rpd.program_type, rpd.total_hours) if rpd else None))


@teacher_required
@require_POST
def version_new(request, pk):
    disc = _disc(request, pk)
    v = UMKVersion.objects.create(discipline=disc)
    RPD.objects.create(version=v)
    messages.success(request, f'Создан черновик версии УМК {v.academic_year}, сем. {v.semester}')
    return redirect('t_disc', pk=disc.pk)


@teacher_required
def version_edit(request, vid):
    v = _version(request, vid)
    form = VersionForm(request.POST or None, instance=v)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Параметры версии обновлены')
        return redirect('t_disc', pk=v.discipline_id)
    return render(request, 'teacher/version_form.html', {'form': form, 'v': v, 'disc': v.discipline})


@teacher_required
@require_POST
def version_publish(request, vid):
    v = _version(request, vid)
    try:
        v.publish()
    except IntegrityError:
        # Параллельная публикация другой версии: транзакция откатана целиком,
        # состояние «две опубликованные версии» не возникло (DISC-3).
        messages.error(request, 'Конфликт публикации: другая версия была опубликована одновременно. Повторите действие.')
        return redirect('t_disc', pk=v.discipline_id)
    messages.success(request, 'Версия опубликована. Прежняя опубликованная версия переведена в архив (DISC-3).')
    return redirect('t_disc', pk=v.discipline_id)


@teacher_required
def rpd_edit(request, pk):
    disc = _disc(request, pk)
    v = _active(disc)
    rpd, _ = RPD.objects.get_or_create(version=v)
    form = RPDForm(request.POST or None, request.FILES or None, instance=rpd, version=v)
    if request.method == 'POST' and form.is_valid():
        rpd = form.save()
        if 'file' in request.FILES:
            rpd.file_updated = timezone.now()
            rpd.save(update_fields=['file_updated'])
        w = norms.min_hours_warning(rpd.program_type, rpd.total_hours)
        if w:
            messages.warning(request, w)
        messages.success(request, 'РПД сохранена')
        return redirect('t_disc', pk=disc.pk)
    return render(request, 'teacher/rpd_form.html', {'form': form, 'disc': disc, 'version': v, 'rpd': rpd})


@teacher_required
@require_POST
def norm_apply(request, pk):
    disc = _disc(request, pk)
    v = _active(disc)
    norm = get_object_or_404(NormEntry, pk=request.POST.get('norm_id'))
    rpd, _ = RPD.objects.get_or_create(version=v)
    rpd.apply_norm(norm)
    messages.success(request, f'Применена норма «{norm.name}»: {norm.total_hours} ч (NORM-3).')
    w = norms.min_hours_warning(rpd.program_type, rpd.total_hours)
    if w:
        messages.warning(request, w)
    return redirect('t_disc', pk=disc.pk)


@teacher_required
def calculator(request, pk):
    disc = _disc(request, pk)
    v = _active(disc)
    form = CalculatorForm(request.POST or None)
    preview = None
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        ratios = {'lecture': cd['r_lecture'], 'practice': cd['r_practice'], 'lab': cd['r_lab'],
                  'srs': cd['r_srs'], 'control': cd['r_control']}
        parts = norms.distribute(cd['total_hours'], ratios)
        if 'apply' in request.POST:
            rpd, _ = RPD.objects.get_or_create(version=v)
            rpd.program_type = cd['program_type']
            rpd.total_hours = cd['total_hours']
            rpd.h_lecture, rpd.h_practice = parts['lecture'], parts['practice']
            rpd.h_lab, rpd.h_srs, rpd.h_control = parts['lab'], parts['srs'], parts['control']
            rpd.save()
            w = norms.min_hours_warning(rpd.program_type, rpd.total_hours)
            if w:
                messages.warning(request, w)
            messages.success(request, 'Трудоёмкость рассчитана и записана в РПД (NORM-4).')
            return redirect('t_disc', pk=disc.pk)
        preview = parts
    return render(request, 'teacher/calculator.html',
                  {'form': form, 'disc': disc, 'preview': preview, 'quick': norms.QUICK_HOURS})


# ---- Справочник норм (NORM-2) ----

@teacher_required
def norms_list(request):
    return render(request, 'teacher/norms.html', {
        'entries': NormEntry.objects.filter(is_archived=False),
        'archived': NormEntry.objects.filter(is_archived=True),
    })


@teacher_required
def norm_edit(request, pk=None):
    entry = get_object_or_404(NormEntry, pk=pk) if pk else None
    form = NormEntryForm(request.POST or None, instance=entry)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Запись справочника сохранена')
        return redirect('t_norms')
    return render(request, 'teacher/norm_form.html', {'form': form, 'entry': entry})


@teacher_required
@require_POST
def norm_archive(request, pk):
    """Архивирование записи справочника: запись скрывается из основного списка,
    но сохраняется и может быть возвращена обратно."""
    entry = get_object_or_404(NormEntry, pk=pk)
    entry.is_archived = True
    entry.save(update_fields=['is_archived'])
    messages.success(request, f'Запись «{entry.name}» помещена в архив. Её можно вернуть из блока «Архив».')
    return redirect('t_norms')


@teacher_required
@require_POST
def norm_unarchive(request, pk):
    """Возврат записи из архива в основной список справочника."""
    entry = get_object_or_404(NormEntry, pk=pk)
    entry.is_archived = False
    entry.save(update_fields=['is_archived'])
    messages.success(request, f'Запись «{entry.name}» возвращена в список справочника.')
    return redirect('t_norms')


@teacher_required
@require_POST
def norm_delete(request, pk):
    get_object_or_404(NormEntry, pk=pk).delete()
    messages.success(request, 'Запись справочника удалена')
    return redirect('t_norms')


@teacher_required
def competency_new(request):
    form = CompetencyForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        c = form.save()
        messages.success(request, f'Компетенция {c.code} добавлена в справочник')
        return redirect(request.GET.get('next') or 't_norms')
    return render(request, 'teacher/competency_form.html', {'form': form})


# ---- Материалы (MAT) ----

@teacher_required
def materials(request, pk):
    disc = _disc(request, pk)
    v = _active(disc)
    return render(request, 'teacher/tab_materials.html', _ctx(disc, 'materials', materials=v.materials.all()))


@teacher_required
def material_edit(request, pk, mid=None):
    disc = _disc(request, pk)
    v = _active(disc)
    m = get_object_or_404(Material, pk=mid, version=v) if mid else None
    form = MaterialForm(request.POST or None, request.FILES or None, instance=m)
    if request.method == 'POST' and form.is_valid():
        mat = form.save(commit=False)
        mat.version = v
        mat.save()
        messages.success(request, 'Материал сохранён')
        return redirect('t_materials', pk=disc.pk)
    return render(request, 'teacher/material_form.html', {'form': form, 'disc': disc, 'm': m})


@teacher_required
@require_POST
def material_delete(request, pk, mid):
    disc = _disc(request, pk)
    get_object_or_404(Material, pk=mid, version__discipline=disc).delete()
    messages.success(request, 'Материал удалён')
    return redirect('t_materials', pk=disc.pk)


# ---- Тесты/практики и банк вопросов (TEST) ----

@teacher_required
def assessments(request, pk):
    disc = _disc(request, pk)
    v = _active(disc)
    return render(request, 'teacher/tab_assessments.html',
                  _ctx(disc, 'assessments', assessments=v.assessments.all(), bank_count=v.questions.count()))


@teacher_required
def assessment_new(request, pk):
    disc = _disc(request, pk)
    v = _active(disc)
    form = AssessmentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        a = form.save(commit=False)
        a.version = v
        a.save()
        messages.success(request, 'Оценочный материал создан. Добавьте вопросы.')
        return redirect('t_assessment_edit', aid=a.pk)
    return render(request, 'teacher/assessment_form.html', {'form': form, 'disc': disc, 'a': None})


@teacher_required
def assessment_edit(request, aid):
    a = get_object_or_404(Assessment, pk=aid, version__discipline__owner=request.user)
    disc = a.version.discipline
    form = AssessmentForm(request.POST or None, instance=a)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Настройки сохранены')
        return redirect('t_assessment_edit', aid=a.pk)
    composition = a.assessment_questions.select_related('question').order_by('order')
    included = set(a.questions.values_list('id', flat=True))
    bank = a.version.questions.exclude(id__in=included)
    return render(request, 'teacher/assessment_form.html',
                  {'form': form, 'disc': disc, 'a': a, 'composition': composition, 'bank': bank})


@teacher_required
@require_POST
def assessment_delete(request, aid):
    a = get_object_or_404(Assessment, pk=aid, version__discipline__owner=request.user)
    pk = a.version.discipline_id
    a.delete()
    messages.success(request, 'Оценочный материал удалён')
    return redirect('t_assessments', pk=pk)


@teacher_required
def question_new(request, vid):
    v = _version(request, vid)
    form = QuestionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        q = form.save(v)
        aid = request.GET.get('assessment')
        if aid:
            a = get_object_or_404(Assessment, pk=aid, version=v)
            AssessmentQuestion.objects.create(assessment=a, question=q,
                                              order=a.assessment_questions.count())
            messages.success(request, 'Вопрос создан и добавлен в оценочный материал')
            return redirect('t_assessment_edit', aid=a.pk)
        messages.success(request, 'Вопрос добавлен в банк')
        return redirect('t_bank', vid=v.pk)
    return render(request, 'teacher/question_form.html',
                  {'form': form, 'v': v, 'disc': v.discipline, 'aid': request.GET.get('assessment')})


@teacher_required
def question_edit(request, qid):
    q = get_object_or_404(Question, pk=qid, version__discipline__owner=request.user)
    form = QuestionForm(request.POST or None, instance=q)
    if request.method == 'POST' and form.is_valid():
        form.save(q.version)
        messages.success(request, 'Вопрос сохранён')
        return redirect('t_bank', vid=q.version_id)
    return render(request, 'teacher/question_form.html', {'form': form, 'v': q.version, 'disc': q.version.discipline, 'q': q})


@teacher_required
@require_POST
def question_delete(request, qid):
    q = get_object_or_404(Question, pk=qid, version__discipline__owner=request.user)
    vid = q.version_id
    q.delete()
    messages.success(request, 'Вопрос удалён')
    return redirect('t_bank', vid=vid)


@teacher_required
@require_POST
def aq_pick(request, aid):
    a = get_object_or_404(Assessment, pk=aid, version__discipline__owner=request.user)
    ids = request.POST.getlist('qids')
    order = a.assessment_questions.count()
    for q in Question.objects.filter(id__in=ids, version=a.version):
        AssessmentQuestion.objects.get_or_create(assessment=a, question=q, defaults={'order': order})
        order += 1
    messages.success(request, 'Вопросы добавлены из банка')
    return redirect('t_assessment_edit', aid=a.pk)


@teacher_required
@require_POST
def aq_remove(request, aid, qid):
    a = get_object_or_404(Assessment, pk=aid, version__discipline__owner=request.user)
    AssessmentQuestion.objects.filter(assessment=a, question_id=qid).delete()
    return redirect('t_assessment_edit', aid=a.pk)


@teacher_required
@require_POST
def aq_move(request, aid, qid, direction):
    a = get_object_or_404(Assessment, pk=aid, version__discipline__owner=request.user)
    links = list(a.assessment_questions.order_by('order', 'id'))
    ids = [l.question_id for l in links]
    if qid in ids:
        i = ids.index(qid)
        j = i - 1 if direction == 'up' else i + 1
        if 0 <= j < len(links):
            links[i], links[j] = links[j], links[i]
            for pos, l in enumerate(links):
                l.order = pos
                l.save(update_fields=['order'])
    return redirect('t_assessment_edit', aid=a.pk)


@teacher_required
def bank(request, vid):
    v = _version(request, vid)
    return render(request, 'teacher/bank.html',
                  {'v': v, 'disc': v.discipline, 'questions': v.questions.select_related('competency')})


@teacher_required
def import_template(request, vid):
    _version(request, vid)
    return FileResponse(imports.build_template(), as_attachment=True, filename='shablon_voprosov.xlsx')


@teacher_required
def import_questions(request, vid):
    v = _version(request, vid)
    disc = v.discipline
    if request.method == 'POST' and 'confirm' in request.POST:
        rows = request.session.get('import_preview') or []
        created = 0
        for r in rows:
            if r['errors']:
                continue
            f = r['fields']
            comp = Competency.objects.filter(pk=f['competency_id']).first() if f.get('competency_id') else None
            Question.objects.create(version=v, qtype=f['qtype'], text=f['text'], points=f['points'],
                                    competency=comp, data=f['data'], essay_mode=f['essay_mode'],
                                    explanation=f['explanation'])
            created += 1
        request.session.pop('import_preview', None)
        messages.success(request, f'Импортировано вопросов: {created}')
        return redirect('t_bank', vid=v.pk)
    form = ImportForm(request.POST or None, request.FILES or None)
    preview = None
    if request.method == 'POST' and 'upload' in request.POST and form.is_valid():
        raw_rows = imports.read_rows(form.cleaned_data['file'])
        preview = []
        for i, raw in enumerate(raw_rows, start=2):
            fields, errors = imports.validate_row(raw, v)
            preview.append({'num': i, 'raw': raw[:6], 'errors': errors,
                            'fields': {**fields, 'competency_id': fields['competency'].id if fields.get('competency') else None,
                                       'competency': None}})
        request.session['import_preview'] = preview
        ok = sum(1 for p in preview if not p['errors'])
        messages.info(request, f'Строк: {len(preview)}, корректных: {ok}, с ошибками: {len(preview) - ok}. '
                               f'Проверьте предпросмотр и подтвердите импорт (IMP-3).')
    return render(request, 'teacher/import.html', {'form': form, 'v': v, 'disc': disc, 'preview': preview})


# ---- ФОС (FOS) ----

@teacher_required
def fos_page(request, pk):
    disc = _disc(request, pk)
    v = _active(disc)
    comps = list(v.competencies.all())
    cols = ([{'label': f'{a.get_kind_display()}: {a.title}', 'obj': a} for a in v.assessments.all()]
            + [{'label': f'{it.get_kind_display()}: {it.text[:40]}', 'obj': it} for it in v.fos_items.all()])
    matrix = []
    for c in comps:
        row = {'comp': c, 'cells': []}
        for col in cols:
            obj = col['obj']
            if isinstance(obj, Assessment):
                hit = any(q.competency_id == c.id for q in obj.ordered_questions())
            else:
                hit = obj.competencies.filter(id=c.id).exists()
            row['cells'].append(hit)
        matrix.append(row)
    return render(request, 'teacher/tab_fos.html', _ctx(
        disc, 'fos', items=v.fos_items.all(), matrix=matrix, cols=cols, comps=comps))


@teacher_required
def fos_item_edit(request, pk, iid=None):
    disc = _disc(request, pk)
    v = _active(disc)
    item = get_object_or_404(FOSItem, pk=iid, version=v) if iid else None
    form = FOSItemForm(request.POST or None, instance=item)
    if request.method == 'POST' and form.is_valid():
        it = form.save(commit=False)
        it.version = v
        it.save()
        form.save_m2m()
        messages.success(request, 'Запись ФОС сохранена')
        return redirect('t_fos', pk=disc.pk)
    return render(request, 'teacher/fos_form.html', {'form': form, 'disc': disc, 'item': item})


@teacher_required
@require_POST
def fos_item_delete(request, pk, iid):
    disc = _disc(request, pk)
    get_object_or_404(FOSItem, pk=iid, version__discipline=disc).delete()
    messages.success(request, 'Запись ФОС удалена')
    return redirect('t_fos', pk=disc.pk)


@teacher_required
def fos_export(request, pk, fmt):
    disc = _disc(request, pk)
    v = _active(disc)
    safe = disc.title.replace(' ', '_')[:40]
    if fmt == 'docx':
        return FileResponse(exports.fos_docx(v), as_attachment=True, filename=f'FOS_{safe}.docx')
    if fmt == 'pdf':
        return FileResponse(exports.fos_pdf(v), as_attachment=True, filename=f'FOS_{safe}.pdf')
    raise Http404


# ---- Студенты, проверка, журнал ----

@teacher_required
def students_tab(request, pk):
    disc = _disc(request, pk)
    return render(request, 'teacher/tab_students.html', _ctx(
        disc, 'students', enrollments=disc.enrollments.select_related('student')))


@teacher_required
@require_POST
def code_regen(request, pk):
    disc = _disc(request, pk)
    from ..models import gen_invite_code
    disc.invite_code = gen_invite_code()
    disc.save(update_fields=['invite_code'])
    messages.success(request, 'Код приглашения обновлён. Старый код больше не работает (AUTH-4).')
    return redirect('t_students', pk=disc.pk)


@teacher_required
def review_queue(request):
    attempts = (Attempt.objects.filter(status=Attempt.PENDING,
                                       assessment__version__discipline__owner=request.user)
                .select_related('student', 'assessment', 'assessment__version__discipline'))
    return render(request, 'teacher/review.html', {'attempts': attempts})


@teacher_required
def review_attempt(request, attempt_id):
    attempt = get_object_or_404(Attempt, pk=attempt_id,
                                assessment__version__discipline__owner=request.user)
    manual = attempt.answers.filter(question__qtype='essay', question__essay_mode='manual').select_related('question')
    if request.method == 'POST':
        ok = True
        for aa in manual:
            raw = request.POST.get(f'score_{aa.id}', '').strip()
            try:
                val = float(raw.replace(',', '.'))
                if not (0 <= val <= aa.question.points):
                    raise ValueError
                aa.manual_score = val
                # SEC-XSS/SEC-SIZE: комментарий преподавателя — plain text с лимитом
                aa.comment = sanitize_text(request.POST.get(f'comment_{aa.id}', ''), MAX_SHORT_LEN)
                aa.save()
            except ValueError:
                ok = False
                messages.error(request, f'Балл для вопроса «{aa.question.text[:50]}» должен быть числом 0…{aa.question.points:g}')
        if ok:
            grading.finalize(attempt)
            messages.success(request, 'Проверка завершена, итог выставлен студенту (TEST-6).')
            return redirect('t_review')
    return render(request, 'teacher/review_form.html', {'attempt': attempt, 'manual': manual})


@teacher_required
def journal(request, pk):
    disc = _disc(request, pk)
    jd = exports.journal_data(disc)
    return render(request, 'teacher/tab_journal.html', _ctx(disc, 'journal', jd=jd))


@teacher_required
def journal_export(request, pk, fmt):
    disc = _disc(request, pk)
    safe = disc.title.replace(' ', '_')[:40]
    if fmt == 'xlsx':
        return FileResponse(exports.journal_xlsx(disc), as_attachment=True, filename=f'Zhurnal_{safe}.xlsx')
    if fmt == 'csv':
        return FileResponse(exports.journal_csv(disc), as_attachment=True, filename=f'Zhurnal_{safe}.csv')
    raise Http404


@teacher_required
def stats(request, aid):
    a = get_object_or_404(Assessment, pk=aid, version__discipline__owner=request.user)
    return render(request, 'teacher/stats.html',
                  {'a': a, 'disc': a.version.discipline, 'st': exports.assessment_stats(a)})
