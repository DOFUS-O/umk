# -*- coding: utf-8 -*-
"""Защищённая выдача файлов (AUTH-5): только владельцу или зачисленному студенту."""
import os

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404

from ..models import Material, RPD, Enrollment


def _can_access_version(user, version):
    if user.is_teacher or user.is_superuser:
        return version.discipline.owner_id == user.id or user.is_superuser
    if version.status != version.PUBLISHED or version.discipline.is_archived:
        return False
    return Enrollment.objects.filter(student=user, discipline=version.discipline).exists()


def material_file(request, pk):
    m = get_object_or_404(Material, pk=pk)
    if not m.file or not _can_access_version(request.user, m.version):
        raise Http404
    resp = FileResponse(m.file.open('rb'), as_attachment=not m.is_pdf(),
                        filename=os.path.basename(m.file.name))
    if m.is_pdf():
        resp['Content-Type'] = 'application/pdf'
        resp['Content-Disposition'] = f'inline; filename="{os.path.basename(m.file.name)}"'
    return resp


def rpd_file(request, version_id):
    rpd = get_object_or_404(RPD, version_id=version_id)
    if not rpd.file or not _can_access_version(request.user, rpd.version):
        raise Http404
    is_pdf = rpd.file.name.lower().endswith('.pdf')
    resp = FileResponse(rpd.file.open('rb'), as_attachment=not is_pdf,
                        filename=os.path.basename(rpd.file.name))
    if is_pdf:
        resp['Content-Type'] = 'application/pdf'
        resp['Content-Disposition'] = f'inline; filename="{os.path.basename(rpd.file.name)}"'
    return resp
