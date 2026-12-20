# -*- coding: utf-8 -*-
"""Проверка индексов и ограничений целостности (запросы журнала/статистики)."""
from django.db import connection, IntegrityError, transaction
from django.test import TestCase

from .models import (Attempt, AttemptAnswer, Discipline, Enrollment, Material,
                     Question, User)


def _schema_names():
    with connection.cursor() as c:
        c.execute("SELECT name FROM sqlite_master WHERE type IN ('index','unique')")
        return {r[0] for r in c.fetchall()}


class IndexesTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('t1', password='x')
        self.student = User.objects.create_user('s1', password='x', role='student')
        self.disc = Discipline.objects.create(title='Математика', owner=self.owner)

    def test_db_objects_exist(self):
        names = _schema_names()
        for expected in ['idx_attempt_student_assess', 'idx_attempt_assess_status',
                         'idx_attempt_version_student', 'idx_answer_attempt_manual',
                         'idx_material_version_order', 'idx_question_version',
                         'idx_question_version_type', 'idx_version_disc_status',
                         'idx_disc_owner_alive', 'idx_assess_version_open']:
            self.assertIn(expected, names, f'нет индекса {expected}')
        # уникальные ограничения создаются как sqlite_autoindexes/индексы по constraint
        self.assertTrue(any('uniq_enrollment' in n or 'enrollment_student' in n for n in names))
        self.assertTrue(any('uniq_attempt_question' in n or 'attemptanswer_attempt' in n for n in names))

    def test_plans_use_indexes(self):
        with connection.cursor() as c:
            for sql, params in [
                ("SELECT id FROM core_attempt WHERE student_id=%s AND assessment_id=%s", (1, 1)),
                ("SELECT id FROM core_attemptanswer WHERE attempt_id=%s AND question_id=%s", (1, 1)),
                ("SELECT id FROM core_material WHERE version_id=%s ORDER BY \"order\" LIMIT 20", (1,)),
                ("SELECT id FROM core_question WHERE version_id=%s", (1,)),
                ("SELECT id FROM core_enrollment WHERE student_id=%s AND discipline_id=%s", (1, 1)),
            ]:
                c.execute('EXPLAIN QUERY PLAN ' + sql, params)
                plan = ' '.join(str(r) for r in c.fetchall())
                self.assertNotIn('SCAN', plan.upper(), f'секвенционный сканирование: {plan}')

    def test_enrollment_unique(self):
        Enrollment.objects.create(student=self.student, discipline=self.disc)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enrollment.objects.create(student=self.student, discipline=self.disc)

    def test_attempt_answer_unique(self):
        from .models import Assessment, UMKVersion
        v = UMKVersion.objects.create(discipline=self.disc, academic_year='2026/27')
        a = Assessment.objects.create(version=v, title='Тест')
        q = Question.objects.create(version=v, qtype='single', text='?', points=1)
        att = Attempt.objects.create(student=self.student, assessment=a, version=v)
        AttemptAnswer.objects.create(attempt=att, question=q, answer=[1])
        with self.assertRaises(IntegrityError), transaction.atomic():
            AttemptAnswer.objects.create(attempt=att, question=q, answer=[2])

    def test_single_in_progress_attempt(self):
        from .models import Assessment, UMKVersion
        from .services import grading
        v = UMKVersion.objects.create(discipline=self.disc, academic_year='2026/27')
        a = Assessment.objects.create(version=v, title='Тест')
        first = grading.start_attempt(self.student, a)
        second = grading.start_attempt(self.student, a)  # гонка -> та же попытка
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Attempt.objects.filter(student=self.student, assessment=a).count(), 1)
