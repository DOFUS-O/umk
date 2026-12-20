# -*- coding: utf-8 -*-
from django.contrib import messages
from django.contrib.auth import login
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django_ratelimit.decorators import ratelimit

from ..forms import StudentRegisterForm


def _ratelimited(request):
    return HttpResponse(
        'Слишком много попыток. Повторите через минуту (защита от подбора).', status=429)


def root(request):
    if not request.user.is_authenticated:
        return redirect('login')
    if request.user.is_teacher or request.user.is_superuser:
        return redirect('t_dashboard')
    return redirect('s_home')


@never_cache
@ratelimit(key='ip', rate='5/m', method=['POST'], block=True, on_limit=_ratelimited)
def register(request):
    if request.user.is_authenticated:
        return redirect('root')
    form = StudentRegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, 'Регистрация завершена. Введите код приглашения дисциплины.')
        return redirect('s_home')
    return render(request, 'auth/register.html', {'form': form})
