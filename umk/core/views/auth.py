# -*- coding: utf-8 -*-
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django_ratelimit.decorators import ratelimit

from ..forms import StudentRegisterForm


def _ratelimited(request, exception=None):
    return HttpResponse(
        'Слишком много попыток. Повторите через минуту (защита от подбора).', status=429)


def root(request):
    if not request.user.is_authenticated:
        return redirect('login')
    if request.user.is_teacher or request.user.is_superuser:
        return redirect('t_dashboard')
    return redirect('s_home')


@never_cache
@ratelimit(key='ip', rate='5/m', method=['POST'], block=True)
def register(request):
    if request.user.is_authenticated:
        return redirect('root')
    # SEC-REG: в закрытом режиме (боевом по умолчанию) саморегистрация недоступна —
    # аккаунты создаёт администратор и выдаёт коды приглашений.
    if not getattr(settings, 'ALLOW_SELF_REGISTRATION', True):
        return render(request, 'auth/register_closed.html', status=403)
    form = StudentRegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, 'Регистрация завершена. Введите код приглашения дисциплины.')
        return redirect('s_home')
    return render(request, 'auth/register.html', {'form': form})
