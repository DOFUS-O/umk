# -*- coding: utf-8 -*-
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from functools import wraps

from .models import User


def role_required(role):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if request.user.role != role and not request.user.is_superuser:
                raise PermissionDenied('Доступ только для роли: ' + role)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


teacher_required = role_required(User.TEACHER)
student_required = role_required(User.STUDENT)
