# -*- coding: utf-8 -*-
"""Проверки DISC-3, INT-2 (оптимистичная блокировка), уникальность invite_code, DISC-6."""
from django.test import TestCase
from django.db import transaction
from django.utils import timezone

from core.models import (Discipline, UMKVersion, User, RPD, Assessment, Attempt,
                         gen_invite_code, INVITE_ALPHABET)
from core.forms import VersionForm, RPDForm, AssessmentForm


def make_teacher():
    return User.objects.create_user('t1', password='x', role='teacher')


class Disc3AtomicPublishTests(TestCase):
    def setUp(self):
        self.t = make_teacher()
        self.d = Discipline.objects.create(title='Д', owner=self.t)
        self.v1 = UMKVersion.objects.create(discipline=self.d)
        self.v2 = UMKVersion.objects.create(discipline=self.d)

    def test_publish_archives_previous_atomically(self):
        self.v1.publish()
        self.v2.publish()
        self.v1.refresh_from_db(); self.v2.refresh_from_db()
        self.assertEqual((self.v1.status, self.v2.status), ('archived', 'published'))
        self.assertEqual(self.d.versions.filter(status='published').count(), 1)

    def test_rollback_leaves_no_double_published(self):
        self.v1.publish()
        with self.assertRaises(Exception):
            with transaction.atomic():
                self.v2.publish()
                raise RuntimeError('сбой в середине транзакции')
        self.v1.refresh_from_db(); self.v2.refresh_from_db()
        self.assertEqual(self.v1.status, 'published')   # откат: прежняя не заархивирована
        self.assertEqual(self.v2.status, 'draft')       # и новая не опубликована
        self.assertEqual(self.d.versions.filter(status='published').count(), 1)

    def test_db_constraint_blocks_second_published(self):
        self.v1.publish()
        with self.assertRaises(Exception):
            with transaction.atomic():
                UMKVersion.objects.filter(pk=self.v2.pk).update(status='published')


class InviteCodeTests(TestCase):
    def test_unique_and_alphabet(self):
        codes = {gen_invite_code() for _ in range(50)}
        self.assertEqual(len(codes), 50)
        for c in codes:
            self.assertTrue(set(c) <= set(INVITE_ALPHABET))

    def test_collision_is_skipped(self):
        t = make_teacher()
        d = Discipline.objects.create(title='X', owner=t, invite_code='AAAAAAAA')
        code = gen_invite_code()
        self.assertNotEqual(code, d.invite_code)


class OptimisticLockTests(TestCase):
    def setUp(self):
        self.t = make_teacher()
        self.d = Discipline.objects.create(title='Д', owner=self.t)
        self.v = UMKVersion.objects.create(discipline=self.d)

    def _stale_form(self, form_cls, instance, other_save):
        form = form_cls(data=form_cls.initial_dict_for(instance) if False else None)
        return form

    def test_version_conflict(self):
        f1 = VersionForm(instance=self.v)          # сессия 1 открыла форму
        stamp1 = f1.fields['_lock'].initial
        self.v.t5 = 90; self.v.save()              # сессия 2 сохранилась раньше
        f2 = VersionForm(data={'academic_year': '2027/2028', 'semester': 2,
                               't5': 80, 't4': 60, 't3': 50, '_lock': stamp1},
                         instance=self.v)
        self.assertTrue(f2.is_valid())
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            f2.save()
        self.v.refresh_from_db()
        self.assertEqual(self.v.t5, 90)            # чужая правка не перезаписана

    def test_rpd_conflict(self):
        rpd = RPD.objects.create(version=self.v, total_hours=10, h_lecture=10)
        f1 = RPDForm(instance=rpd)
        stamp1 = f1.fields['_lock'].initial
        rpd.total_hours = 20; rpd.h_lecture = 20; rpd.save()
        f2 = RPDForm(data={'program_type': 'pk', 'total_hours': 30, 'h_lecture': 30,
                           'h_practice': 0, 'h_lab': 0, 'h_srs': 0, 'h_control': 0,
                           'control_form': 'zachet', '_lock': stamp1},
                     instance=rpd, version=self.v)
        self.assertTrue(f2.is_valid(), f2.errors)
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            f2.save()
        rpd.refresh_from_db()
        self.assertEqual(rpd.total_hours, 20)

    def test_assessment_conflict(self):
        a = Assessment.objects.create(version=self.v, title='Тест')
        f1 = AssessmentForm(instance=a)
        stamp1 = f1.fields['_lock'].initial
        a.title = 'Изменён'; a.save()
        f2 = AssessmentForm(data={'kind': 'test', 'title': 'Перезапись', 'time_limit_min': 0,
                                  'attempts_limit': 1, 'pass_percent': 55, '_lock': stamp1},
                            instance=a)
        self.assertTrue(f2.is_valid(), f2.errors)
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            f2.save()
        a.refresh_from_db()
        self.assertEqual(a.title, 'Изменён')

    def test_fresh_lock_saves(self):
        a = Assessment.objects.create(version=self.v, title='Тест')
        f = AssessmentForm(instance=a)
        stamp = f.fields['_lock'].initial
        f2 = AssessmentForm(data={'kind': 'test', 'title': 'Новое', 'time_limit_min': 0,
                                  'attempts_limit': 1, 'pass_percent': 55, '_lock': stamp},
                            instance=a)
        self.assertTrue(f2.is_valid(), f2.errors)
        f2.save()
        a.refresh_from_db()
        self.assertEqual(a.title, 'Новое')


class Disc6SoftDeleteTests(TestCase):
    def setUp(self):
        self.t = make_teacher()
        self.d = Discipline.objects.create(title='Курс', owner=self.t)

    def test_soft_delete_hides_and_frees_code(self):
        code = self.d.invite_code
        self.d.soft_delete()
        self.assertIsNone(Discipline.objects.alive().filter(pk=self.d.pk).first())
        self.assertEqual(Discipline.objects.trash().filter(pk=self.d.pk).count(), 1)
        fresh = Discipline.objects.create(title='Другой курс', owner=self.t)
        self.assertNotEqual(fresh.invite_code, code)
        # старый код больше не находит дисциплину для вступления
        self.assertFalse(Discipline.objects.alive().filter(invite_code=code).exists())

    def test_restore_generates_new_code(self):
        old = self.d.invite_code
        self.d.soft_delete()
        self.d.restore()
        self.d.refresh_from_db()
        self.assertIsNone(self.d.deleted_at)
        self.assertNotEqual(self.d.invite_code, old)

    def test_purge_removes(self):
        self.d.soft_delete()
        self.d.purge()
        self.assertFalse(Discipline.objects.filter(pk=self.d.pk).exists())
