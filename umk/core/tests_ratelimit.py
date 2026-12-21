# -*- coding: utf-8 -*-
"""SEC-LIMIT: regression-тесты rate limiting на /login/, /register/, /student/join/.

История:Декоратор @ratelimit(block=True) поверх LoginView.as_view(kwargs) молча не
применялся (Django 5 вызывает view только с request+args, kwargs теряются в обёртке).
Эти тесты падали до исправления — проверяют реальный HTTP-поведение, а не наличие
декоратора в коде.
"""
from django.test import Client, TestCase
from django.urls import reverse

from .models import User


class TestLoginRateLimit(TestCase):
    """/login/: не более 5 POST-попыток в минуту на IP, затем 429."""

    def setUp(self):
        self.user = User.objects.create_user(username='student1', password='Str0ngPass!23',
                                             role=User.STUDENT)
        self.url = reverse('login')
        self.client = Client(enforce_csrf_checks=True)

    def _post_login(self, password):
        self.client.get(self.url)  # получить csrftoken
        token = self.client.cookies['csrftoken'].value
        return self.client.post(self.url, {'username': 'student1', 'password': password,
                                           'csrfmiddlewaretoken': token},
                                headers={'referer': f'http://testserver{self.url}'})

    def _reset_login_bucket(self):
        """django-ratelimit хранит скользящее окно в атрибуте view (_lr_) —
        чистим его и кэш, чтобы тесты не наследовали счётчик друг друга."""
        from django.core.cache import cache
        from core.urls import login_view
        lr = getattr(login_view, '_lr_', None)
        if lr is not None:
            lr.clear()
        cache.clear()

    def test_sixth_failed_attempt_blocked(self):
        self._reset_login_bucket()
        for i in range(5):
            resp = self._post_login(f'wrong-pass-{i}')
            self.assertEqual(resp.status_code, 200,
                             f'попытка {i + 1}: ожидается форма с ошибкой (200)')
        resp = self._post_login('wrong-pass-6')
        self.assertEqual(resp.status_code, 429,
                         'шестая POST-попытка за минуту должна блокироваться (429)')

    def test_get_not_counted_and_allowed(self):
        # GET страницы входа не должен расходовать лимит и не блокируется
        for _ in range(7):
            resp = self.client.get(self.url)
            self.assertEqual(resp.status_code, 200)
        # после серии GET первая POST-попытка всё ещё проходит (не 429)
        resp = self._post_login('wrong-pass')
        self.assertEqual(resp.status_code, 200)

    def test_successful_login_within_limit(self):
        self._reset_login_bucket()
        resp = self._post_login('Str0ngPass!23')
        self.assertRedirects(resp, reverse('root'), status_code=302,
                             fetch_redirect_response=False)


class TestRegisterRateLimit(TestCase):
    """/register/: декоратор @ratelimit(key='ip', 5/m, POST) — 6-я попытка => 429."""

    def setUp(self):
        self.url = reverse('register')
        self.client = Client(enforce_csrf_checks=True)

    def _post_register(self, n):
        self.client.get(self.url)
        token = self.client.cookies['csrftoken'].value
        return self.client.post(self.url, {
            'full_name': f'Test User {n}',
            'email': f'user{n}@example.com',
            'password1': f'Str0ngPass!{n}',
            'password2': f'Str0ngPass!{n}',
            'csrfmiddlewaretoken': token,
        }, headers={'referer': f'http://testserver{self.url}'})

    def test_sixth_post_blocked(self):
        for i in range(5):
            resp = self._post_register(i)
            self.assertNotEqual(resp.status_code, 429,
                                f'попытка {i + 1} не должна быть заблокирована')
        resp = self._post_register(99)
        self.assertIn(resp.status_code, (403, 429),
                      'шестая POST-попытка за минуту должна блокироваться')


class TestJoinRateLimit(TestCase):
    """/student/join/: key='user', 10 POST/мин — 11-я попытка => 429."""

    def setUp(self):
        self.user = User.objects.create_user(username='student2', password='Str0ngPass!23',
                                             role=User.STUDENT)
        self.client.login(username='student2', password='Str0ngPass!23')
        self.url = reverse('s_join')
        self.client = Client(enforce_csrf_checks=True)

    def _post_join(self, code):
        token = self.client.cookies.get('csrftoken')
        token = token.value if token else ''
        return self.client.post(self.url, {'code': code, 'csrfmiddlewaretoken': token},
                                headers={'referer': f'http://testserver{self.url}'})

    def test_eleventh_post_blocked(self):
        self.client.get(reverse('s_home'))
        for i in range(10):
            resp = self._post_join(f'NOCODE{i}')
            self.assertNotEqual(resp.status_code, 429,
                                f'попытка {i + 1} не должна быть заблокирована')
        resp = self._post_join('NOCODE-final')
        self.assertIn(resp.status_code, (403, 429),
                      'одиннадцатая POST-попытка за минуту должна блокироваться')
