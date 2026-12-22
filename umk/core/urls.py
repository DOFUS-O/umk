# -*- coding: utf-8 -*-
from django.contrib.auth import views as auth_views
from django.urls import path
from django_ratelimit.decorators import ratelimit

from . import views as v
from .forms import LoginForm


# Обработчик 403 для заблокированных django-ratelimit запросов -> 429 Too Many Requests.
# Подключается через handler403 в config/urls.py (block=True поднимает Ratelimited -> 403).
# Django отдаёт через handler403 и обычное PermissionDenied (403), поэтому различаем:
# Ratelimited — подкласс PermissionDenied (django_ratelimit/exceptions.py), его превращаем
# в 429; все прочие отказы доступа остаются честным 403 (иначе AUTH-5 не проходит).
def ratelimited_handler(request, exception=None):
    from django.http import JsonResponse, HttpResponse
    from django_ratelimit.exceptions import Ratelimited
    if not isinstance(exception, Ratelimited):
        # Штатная страница 403 (доступ запрещён ролью/правами)
        return HttpResponse('Доступ запрещён.', status=403)
    if request.path.startswith('/api/'):
        return JsonResponse({'error': 'rate_limited'}, status=429)
    return HttpResponse(
        'Слишком много попыток. Повторите через минуту (защита от подбора).', status=429)


# SEC-LIMIT: защита /login/ от брутфорса — не более 5 POST-попыток в минуту на IP
login_view = ratelimit(key='ip', rate='5/m', method=['POST'], block=True)(
    
    auth_views.LoginView.as_view(template_name='auth/login.html',
                                 authentication_form=LoginForm,
                                 redirect_authenticated_user=True))

urlpatterns = [
    path('', v.root, name='root'),
    path('login/', login_view, name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('register/', v.register, name='register'),

    # Преподаватель
    path('teacher/', v.dashboard, name='t_dashboard'),
    path('teacher/disciplines/new/', v.disc_new, name='t_disc_new'),
    path('teacher/d/<int:pk>/', v.disc_umk, name='t_disc'),
    path('teacher/d/<int:pk>/edit/', v.disc_edit, name='t_disc_edit'),
    path('teacher/d/<int:pk>/delete/', v.disc_delete, name='t_disc_delete'),
    path('teacher/d/<int:pk>/restore/', v.disc_restore, name='t_disc_restore'),
    path('teacher/d/<int:pk>/purge/', v.disc_purge, name='t_disc_purge'),
    path('teacher/d/<int:pk>/versions/new/', v.version_new, name='t_version_new'),
    path('teacher/v/<int:vid>/edit/', v.version_edit, name='t_version_edit'),
    path('teacher/v/<int:vid>/publish/', v.version_publish, name='t_version_publish'),
    path('teacher/d/<int:pk>/rpd/', v.rpd_edit, name='t_rpd'),
    path('teacher/d/<int:pk>/norm/apply/', v.norm_apply, name='t_norm_apply'),
    path('teacher/d/<int:pk>/calc/', v.calculator, name='t_calc'),
    path('teacher/norms/', v.norms_list, name='t_norms'),
    path('teacher/norms/new/', v.norm_edit, name='t_norm_new'),
    path('teacher/norms/<int:pk>/edit/', v.norm_edit, name='t_norm_edit'),
    path('teacher/norms/<int:pk>/archive/', v.norm_archive, name='t_norm_archive'),
    path('teacher/norms/<int:pk>/unarchive/', v.norm_unarchive, name='t_norm_unarchive'),
    path('teacher/norms/<int:pk>/delete/', v.norm_delete, name='t_norm_delete'),
    path('teacher/competencies/new/', v.competency_new, name='t_comp_new'),
    path('teacher/d/<int:pk>/materials/', v.materials, name='t_materials'),
    path('teacher/d/<int:pk>/materials/new/', v.material_edit, name='t_material_new'),
    path('teacher/d/<int:pk>/materials/<int:mid>/edit/', v.material_edit, name='t_material_edit'),
    path('teacher/d/<int:pk>/materials/<int:mid>/delete/', v.material_delete, name='t_material_delete'),
    path('teacher/d/<int:pk>/assessments/', v.assessments, name='t_assessments'),
    path('teacher/d/<int:pk>/assessments/new/', v.assessment_new, name='t_assessment_new'),
    path('teacher/a/<int:aid>/edit/', v.assessment_edit, name='t_assessment_edit'),
    path('teacher/a/<int:aid>/delete/', v.assessment_delete, name='t_assessment_delete'),
    path('teacher/a/<int:aid>/pick/', v.aq_pick, name='t_aq_pick'),
    path('teacher/a/<int:aid>/q/<int:qid>/remove/', v.aq_remove, name='t_aq_remove'),
    path('teacher/a/<int:aid>/q/<int:qid>/move/<str:direction>/', v.aq_move, name='t_aq_move'),
    path('teacher/a/<int:aid>/stats/', v.stats, name='t_stats'),
    path('teacher/v/<int:vid>/bank/', v.bank, name='t_bank'),
    path('teacher/v/<int:vid>/bank/new/', v.question_new, name='t_question_new'),
    path('teacher/q/<int:qid>/edit/', v.question_edit, name='t_question_edit'),
    path('teacher/q/<int:qid>/delete/', v.question_delete, name='t_question_delete'),
    path('teacher/v/<int:vid>/import/', v.import_questions, name='t_import'),
    path('teacher/v/<int:vid>/import/template/', v.import_template, name='t_import_template'),
    path('teacher/d/<int:pk>/fos/', v.fos_page, name='t_fos'),
    path('teacher/d/<int:pk>/fos/new/', v.fos_item_edit, name='t_fos_item_new'),
    path('teacher/d/<int:pk>/fos/<int:iid>/edit/', v.fos_item_edit, name='t_fos_item_edit'),
    path('teacher/d/<int:pk>/fos/<int:iid>/delete/', v.fos_item_delete, name='t_fos_item_delete'),
    path('teacher/d/<int:pk>/fos/export/<str:fmt>/', v.fos_export, name='t_fos_export'),
    path('teacher/d/<int:pk>/students/', v.students_tab, name='t_students'),
    path('teacher/d/<int:pk>/code/regen/', v.code_regen, name='t_code_regen'),
    path('teacher/d/<int:pk>/journal/', v.journal, name='t_journal'),
    path('teacher/d/<int:pk>/journal/export/<str:fmt>/', v.journal_export, name='t_journal_export'),
    path('teacher/review/', v.review_queue, name='t_review'),
    path('teacher/attempt/<int:attempt_id>/review/', v.review_attempt, name='t_review_attempt'),

    # Студент
    path('student/', v.home, name='s_home'),
    path('student/join/', v.join, name='s_join'),
    path('student/d/<int:pk>/', v.disc_view, name='s_disc'),
    path('student/d/<int:pk>/progress/', v.progress, name='s_progress'),
    path('student/a/<int:aid>/start/', v.start, name='s_start'),
    path('student/attempt/<int:attempt_id>/', v.take, name='s_take'),
    path('student/attempt/<int:attempt_id>/save/', v.save, name='s_save'),
    path('student/attempt/<int:attempt_id>/submit/', v.submit, name='s_submit'),
    path('student/attempt/<int:attempt_id>/result/', v.result, name='s_result'),

    # Файлы (защищённая выдача)
    path('file/material/<int:pk>/', v.material_file, name='f_material'),
    path('file/rpd/<int:version_id>/', v.rpd_file, name='f_rpd'),
]
