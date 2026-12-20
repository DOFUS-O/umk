# -*- coding: utf-8 -*-
"""SEC-REG: выдача кодов приглашений для закрытой регистрации.

Использование (боевой режим, регистрация закрыта):
    manage.py gen_invite ivan.petrov@company.ru "Петров Иван Сергеевич"
    manage.py gen_invite --list          # показать активные коды
    manage.py gen_invite --revoke ivan.petrov@company.ru   # отозвать код

Выданный код студент вводит на странице /register/ — аккаунт создаётся
только после проверки кода (код одноразовый, сгорает при регистрации).
"""
import secrets

from django.core.management.base import BaseCommand, CommandError

from core.models import User


def _new_code():
    while True:
        code = secrets.token_hex(6).upper()      # 12 шестнадцатеричных символов
        if not User.objects.filter(invite_code=code).exists():
            return code


class Command(BaseCommand):
    help = 'Выдать / показать / отозвать код приглашения для саморегистрации студента'

    def add_arguments(self, parser):
        parser.add_argument('email', nargs='?', help='E-mail будущего студента (логин)')
        parser.add_argument('full_name', nargs='?', default='', help='ФИО (необязательно)')
        parser.add_argument('--list', action='store_true', dest='list_codes',
                            help='Показать все выданные (не использованные) коды')
        parser.add_argument('--revoke', metavar='EMAIL',
                            help='Отозвать код, привязанный к e-mail')

    def handle(self, *args, **opts):
        if opts['list_codes']:
            qs = User.objects.filter(role=User.STUDENT).exclude(invite_code='')
            if not qs.exists():
                self.stdout.write('Активных кодов приглашения нет.')
            for u in qs.order_by('username'):
                self.stdout.write(f'{u.invite_code}  {u.username}  {u.full_name}')
            return

        if opts['revoke']:
            u = User.objects.filter(username__iexact=opts['revoke'],
                                    invite_code__gt='').first()
            if u is None:
                raise CommandError(f'Код для «{opts["revoke"]}» не найден')
            u.invite_code = ''
            u.save(update_fields=['invite_code'])
            self.stdout.write(self.style.SUCCESS(f'Код для {opts["revoke"]} отозван.'))
            return

        if not opts['email']:
            raise CommandError('Укажите e-mail: manage.py gen_invite user@company.ru "ФИО"')

        email = opts['email'].lower().strip()
        if User.objects.filter(username=email).exists() or \
           User.objects.filter(email=email).exists():
            raise CommandError(f'Пользователь {email} уже существует — код не требуется')

        u = User.objects.create(username=email, email=email, role=User.STUDENT,
                                full_name=opts['full_name'] or '', password=None,
                                is_active=False, invite_code=_new_code())
        self.stdout.write(self.style.SUCCESS(
            f'Код приглашения для {email}: {u.invite_code}\n'
            'Передайте его студенту по защищённому каналу. Код одноразовый; '
            'учётная запись будет создана и активирована после регистрации.'))
