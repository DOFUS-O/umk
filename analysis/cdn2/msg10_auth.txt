# -*- coding: utf-8 -*-
from django.contrib import messages
from django.contrib.auth import login
from django.shortcuts import render, redirect

from ..forms import StudentRegisterForm


def root(request):
    if not request.user.is_authenticated:
        return redirect('login')
    if request.user.is_teacher or request.user.is_superuser:
        return redirect('t_dashboard')
    return redirect('s_home')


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
