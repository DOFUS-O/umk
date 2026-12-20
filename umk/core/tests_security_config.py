# -*- coding: utf-8 -*-
"""SEC-CFG / SEC-NET / SEC-REG: конфигурация из ENV, localhost-привязка,
закрытая регистрация с кодами приглашений."""
import os

from django.test import TestCase, override_settings, modify_settings
from django.urls import reverse

from core.models import User


class EnvDefaultsTests(TestCase):
    """Настройки по умолчанию (демо-режим) безопасны и без wildcard."""

    def test_no_wildcard_hosts_and_csrf(self):
        from django.conf import settings
        self.assertNotIn('*', settings.ALLOWED_HOSTS)
        for o in settings.CSRF_TRUSTED_ORIGINS:
            self.assertNotIn('*', o)

    def test_cookie_and_header_defaults(self):
        from django.conf import settings
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, 'Lax')
        self.assertTrue(settings.SECURE_CONTENT_TYPE_NOSNIFF)
        # в демо reverse-proxy-заголовки не доверяются
        self.assertFalse(settings.USE_X_FORWARDED_HOST)
        self.assertIsNone(settings.SECURE_PROXY_SSL_HEADER)

    def test_env_helpers_parse(self):
        from config.settings import env_bool, env_list
        os.environ['UMK_TEST_FLAG'] = 'yes'
        os.environ['UMK_TEST_LIST'] = 'a, b ,c'
        try:
            self.assertTrue(env_bool('UMK_TEST_FLAG', False))
            self.assertEqual(env_list('UMK_TEST_LIST'), ['a', 'b', 'c'])
        finally:
            del os.environ['UMK_TEST_FLAG'], os.environ['UMK_TEST_LIST']


@override_settings(ALLOW_SELF_REGISTRATION=False)
@modify_settings()
class ClosedRegistrationTests(TestCase):

    def test_register_page_blocked(self):
        r = self.client.get(reverse('register'))
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, 'отключена', status_code=403)

    def test_register_post_blocked(self):
        r = self.client.post(reverse('register'), {
            'full_name': 'Петров П.П.', 'email': 'petr@company.ru',
            'password1': 'strongpass999', 'password2': 'strongpass999'})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(User.objects.filter(email='petr@company.ru').exists())

    def test_login_page_hides_register_link(self):
        r = self.client.get(reverse('login'))
        self.assertNotContains(r, reverse('register'))


class InviteCodeRegistrationTests(TestCase):
    """Режим «код приглашения»: регистрация возможна только с валидным кодом."""

    INVITE = 'ABCD1234'

    def setUp(self):
        # закрытая саморегистрация, но приём кодов включён формой (require_invite)
        self.p = override_settings(ALLOW_SELF_REGISTRATION=True,
                                   REGISTRATION_ALLOWED_EMAIL_DOMAINS=['company.ru'])
        self.p.enable()
        User.objects.create(username='pending@company.ru', email='pending@company.ru',
                            role=User.STUDENT, full_name='Иванов Иван',
                            invite_code=self.INVITE, is_active=False)

    def tearDown(self):
        self.p.disable()

    def _post(self, **over):
        data = {'full_name': 'Иванов И.И.', 'email': 'ivanov@company.ru',
                'password1': 'strongpass999', 'password2': 'strongpass999',
                'invite_code': self.INVITE}
        data.update(over)
        return self.client.post(reverse('register'), data)

    def test_registration_requires_valid_invite(self):
        r = self._post(invite_code='WRONG-CODE')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Неверный код приглашения')
        self.assertFalse(User.objects.filter(email='ivanov@company.ru').exists())

    def test_registration_with_invite_succeeds_and_burns_code(self):
        r = self._post()
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(email='ivanov@company.ru')
        self.assertEqual(u.role, User.STUDENT)
        self.assertEqual(u.invite_code, '')          # код одноразовый
        # служебная запись-носитель кода остаётся неактивной
        self.assertFalse(User.objects.get(username='pending@company.ru').is_active)

    def test_email_domain_restriction(self):
        r = self._post(email='ivanov@gmail.com')
        self.assertContains(r, 'Допустимы только адреса домена')


class ProductionGuardTests(TestCase):
    """Боевой режим не стартует без SECRET_KEY/ALLOWED_HOSTS и включает HTTPS-настройки."""

    def _fresh_settings(self, environ):
        import importlib
        saved = dict(os.environ)
        keys = ['UMK_ENV', 'DEBUG', 'SECRET_KEY', 'ALLOWED_HOSTS',
                'CSRF_TRUSTED_ORIGINS', 'TRUST_PROXY', 'ALLOW_SELF_REGISTRATION',
                'REGISTRATION_ALLOWED_EMAIL_DOMAINS']
        for k in keys:
            os.environ.pop(k, None)
        os.environ.update(environ)
        import sys, threading
        print('[TID] enter tid=%s ident=%s' % (threading.get_ident(), threading.current_thread().ident))
        def _hook(module):
            print('[HOOK] after exec: name=%r DEBUG=%r IS_PROD=%r UMK_ENV=%r tid=%s' % (
                module.__name__, getattr(module,'DEBUG',None), getattr(module,'IS_PROD',None),
                os.environ.get('UMK_ENV'), threading.get_ident()))
        import atexit
        try:
            import config.settings as s
            import importlib.machinery as _m_mach
            _loader = s.__loader__
            _orig_exec = _loader.exec_module
            def _patched(mod):
                _orig_exec(mod)
                _hook(mod)
            _loader.exec_module = _patched
            _rc = importlib.reload(s)
            _loader.exec_module = _orig_exec
            print('[TEST-DBG0] rc.id=%r s.id=%r rc.DEBUG=%r' % (id(_rc), id(s), _rc.DEBUG))
            print('[TEST-DBG] after prod reload: IS_PROD=%r DEBUG=%r UMK_ENV=%r id=%r' % (
                getattr(s, 'IS_PROD', None), getattr(s, 'DEBUG', None),
                os.environ.get('UMK_ENV'), id(s)))
            return s
        finally:
            for k in keys:
                os.environ.pop(k, None)
            os.environ.update(saved)
            import config.settings as s
            importlib.reload(s)

    def test_prod_without_secret_key_raises(self):
        with self.assertRaises(RuntimeError):
            self._fresh_settings({'UMK_ENV': 'production'})

    def test_prod_with_env_values(self):
        s = self._fresh_settings({
            'UMK_ENV': 'production',
            'SECRET_KEY': 'x' * 50,
            'ALLOWED_HOSTS': 'umk.company.local',
            'CSRF_TRUSTED_ORIGINS': 'https://umk.company.local',
            'TRUST_PROXY': 'True',
        })
        print('[TEST-DBG2] s.id=%r DEBUG=%r IS_PROD=%r modfile=%r' % (id(s), s.DEBUG, getattr(s,'IS_PROD',None), s.__file__))
        import sys as _sys
        _m = _sys.modules.get('config.settings')
        print('[TEST-DBG2] sys.modules id=%r DEBUG=%r' % (id(_m), getattr(_m,'DEBUG',None)))
        print('[TEST-DBG4] id=%r DEBUG=%r IS_PROD=%r UMK_ENV=%r' % (id(s), s.DEBUG, getattr(s,'IS_PROD',None), os.environ.get('UMK_ENV')))
        self.assertFalse(s.DEBUG)
        print('[TEST-DBG5] after assertFalse: DEBUG=%r IS_PROD=%r' % (s.DEBUG, s.IS_PROD))
        self.assertEqual(s.ALLOWED_HOSTS, ['umk.company.local'])
        self.assertEqual(s.CSRF_TRUSTED_ORIGINS, ['https://umk.company.local'])
        self.assertTrue(s.SECURE_SSL_REDIRECT)
        self.assertGreaterEqual(s.SECURE_HSTS_SECONDS, 31536000)
        self.assertTrue(s.SESSION_COOKIE_SECURE)
        self.assertTrue(s.CSRF_COOKIE_SECURE)
        self.assertFalse(s.ALLOW_SELF_REGISTRATION)
        self.assertEqual(s.SECURE_PROXY_SSL_HEADER, ('HTTP_X_FORWARDED_PROTO', 'https'))


class InstallerBindTests(TestCase):
    """installer.py по умолчанию привязывается к localhost."""

    def test_server_bind_default_localhost(self):
        import sys
        sys.path.insert(0, os.path.abspath(
            os.path.join(os.path.dirname(__file__), '..', '..')))
        import installer
        saved_argv = list(sys.argv)
        saved_bind = os.environ.pop('UMK_BIND', None)
        try:
            sys.argv = ['installer.py']
            self.assertEqual(installer.server_bind('8000'), '127.0.0.1:8000')
            sys.argv = ['installer.py', '--host', '0.0.0.0']
            self.assertEqual(installer.server_bind('8000'), '0.0.0.0:8000')
        finally:
            sys.argv = saved_argv
            if saved_bind is not None:
                os.environ['UMK_BIND'] = saved_bind
