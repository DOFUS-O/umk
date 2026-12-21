# -*- coding: utf-8 -*-
"""SEC-LIMIT: regression-тесты rate limiting на /login/, /register/, /student/join/.

История: декоратор @ratelimit(block=True) поверх LoginView.as_view(kwargs) молча не
применялся (kwargs терялись в обёртке). Тесты проверяют реальный HTTP-поведение.

Важно про изоляцию: django-ratelimit хранит счётчики в кэше с ключом, включающим
полное имя функции view и номер временного окна (fixed window ~60 c). Простого
cache.clear() между тестами НЕДОСТАТОЧНО: если все запросы теста укладываются в то
же окно, что и предыдущий тест, счётчик восстанавливается после очистки. Поэтому
перед каждым тестом сдвигаем время окна monkeypatch'ем time.time (core.py импортирует
модуль time целиком — патч действует), а после — чистим кэш.
"""
import time as _time_module

from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from .models import User


class RateLimitIsolationMixin:
    """Гарантирует чистое скользящее окно django-ratelimit для каждого теста."""

    def setUp(self):
        super().setUp()
        self._real_time = _time_module.time
        self._base = int(self._real_time()) + 120   # заведомо новое окно
        _time_module.time = lambda: float(self._base)
        cache.clear()
        self.addCleanup(self._restore_rl_state)

    def _restore_rl_state(self):
        _time_module.time = self._real_time
        cache.clear()

    def _advance_window(self, seconds=61):
        """Переводим «часы» в следующее временное окно (лимит сбрасывается)."""
        self._base += seconds


class TestLoginRateLimit(RateLimitIsolationMixin, TestCase):
    """/login/: не более 5 POST-попыток в минуту на IP, затем 429."""

    def setUp(self):
        super().setUp()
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

    def test_sixth_failed_attempt_blocked(self):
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

    def test_window_expiry_unblocks(self):
        # после исчерпания лимита и смены окна попытки снова проходят
        for i in range(5):
            self._post_login(f'wrong-pass-{i}')
        self.assertEqual(self._post_login('wrong-pass-6').status_code, 429)
        self._advance_window()
        resp = self._post_login('wrong-pass-7')
        self.assertEqual(resp.status_code, 200,
                         'в новом временном окне лимит должен сброситься')

    def test_successful_login_within_limit(self):
        resp = self._post_login('Str0ngPass!23')
        self.assertRedirects(resp, reverse('root'), status_code=302,
                             fetch_redirect_response=False)


class TestRegisterRateLimit(RateLimitIsolationMixin, TestCase):
    """/register/: @ratelimit(key='ip', 5/m, только POST) — 6-я POST => блок (429)."""

    def setUp(self):
        super().setUp()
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
        self.assertEqual(resp.status_code, 429,
                         'шестая POST-попытка за минуту должна блокироваться (429)')

    def test_get_not_counted(self):
        # GET не должен расходовать лимит: 7 GET + 5 POST проходят, 6-й POST блокируется
        for _ in range(7):
            self.assertEqual(self.client.get(self.url).status_code, 200)
        for i in range(5):
            resp = self._post_register(i)
            self.assertNotEqual(resp.status_code, 429,
                                f'после GET попытка {i + 1} не должна блокироваться')
        self.assertEqual(self._post_register(99).status_code, 429)


class TestJoinRateLimit(RateLimitIsolationMixin, TestCase):
    """/student/join/: key='user', 10 POST/мин — 11-я попытка => блок (429)."""

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(username='student2', password='Str0ngPass!23',
                                             role=User.STUDENT)
        self.client = Client(enforce_csrf_checks=True)
        self.client.login(username='student2', password='Str0ngPass!23')
        self.url = reverse('s_join')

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
        self.assertEqual(resp.status_code, 429,
                         'одиннадцатая POST-попытка за минуту должна блокироваться (429)')
