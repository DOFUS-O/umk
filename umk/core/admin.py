# -*- coding: utf-8 -*-
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (User, NormEntry, Discipline, UMKVersion, Enrollment, Competency, RPD,
                     Material, Question, Assessment, AssessmentQuestion, FOSItem, Attempt, AttemptAnswer)

admin.site.site_header = 'УМК — администрирование'
admin.site.site_title = 'УМК'


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ['username', 'full_name', 'role', 'is_active']
    list_filter = ['role']
    # SEC-REG: invite_code — код приглашения для закрытой саморегистрации студентов
    fieldsets = UserAdmin.fieldsets + (('УМК', {'fields': ('role', 'full_name', 'invite_code')}),)


@admin.register(NormEntry)
class NormEntryAdmin(admin.ModelAdmin):
    list_display = ['name', 'program_type', 'total_hours', 'is_preset', 'is_archived']
    list_filter = ['program_type', 'is_preset', 'is_archived']


@admin.register(Discipline)
class DisciplineAdmin(admin.ModelAdmin):
    list_display = ['title', 'owner', 'invite_code', 'is_archived']
    list_filter = ['is_archived']


@admin.register(UMKVersion)
class VersionAdmin(admin.ModelAdmin):
    list_display = ['discipline', 'academic_year', 'semester', 'status']
    list_filter = ['status']


@admin.register(Competency)
class CompetencyAdmin(admin.ModelAdmin):
    list_display = ['code', 'category', 'text']
    list_filter = ['category']


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ['text', 'qtype', 'version', 'points']
    list_filter = ['qtype']


@admin.register(Assessment)
class AssessmentAdmin(admin.ModelAdmin):
    list_display = ['title', 'kind', 'version', 'is_open']
    list_filter = ['kind', 'is_open']


@admin.register(Attempt)
class AttemptAdmin(admin.ModelAdmin):
    list_display = ['student', 'assessment', 'status', 'percent', 'grade', 'started_at']
    list_filter = ['status']


admin.site.register(Enrollment)
admin.site.register(RPD)
admin.site.register(Material)
admin.site.register(AssessmentQuestion)
admin.site.register(FOSItem)
admin.site.register(AttemptAnswer)
