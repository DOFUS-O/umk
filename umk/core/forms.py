# -*- coding: utf-8 -*-
from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm

from .models import (User, Discipline, UMKVersion, NormEntry, RPD, Material, Question,
                     Assessment, FOSItem, Competency, QUESTION_TYPES, PROGRAM_TYPES)
from .security import (MAX_TEXT_LEN, MAX_SHORT_LEN, validate_password_strength,
                       validate_upload, sanitize_text, OptimisticLockMixin)

ALLOWED_EXT = {'pdf', 'doc', 'docx', 'ppt', 'pptx', 'xls', 'xlsx', 'txt', 'md', 'zip', 'png', 'jpg', 'jpeg'}


def _file_error(f, allowed_ext, max_mb):
    """SEC-FILE: валидация загрузки — расширение + размер + magic bytes."""
    f.seek(0)
    head = f.read(8192)
    f.seek(0)
    return validate_upload(f.name, f.size, head, allowed_ext, max_mb)


class LoginForm(AuthenticationForm):
    username = forms.CharField(label='Логин / e-mail')


class StudentRegisterForm(forms.Form):
    full_name = forms.CharField(label='ФИО', max_length=200)
    email = forms.EmailField(label='E-mail (логин)')
    password1 = forms.CharField(label='Пароль', widget=forms.PasswordInput, min_length=8,
                                strip=False)
    password2 = forms.CharField(label='Повтор пароля', widget=forms.PasswordInput, strip=False)
    # SEC-REG: в закрытом режиме требуется код приглашения, выданный администратором.
    # Поле скрыто (и не обязательно) только при ALLOW_SELF_REGISTRATION=True (демо).
    invite_code = forms.CharField(label='Код приглашения', max_length=32, required=False,
                                  widget=forms.TextInput(attrs={'autocomplete': 'off'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.require_invite = not getattr(settings, 'ALLOW_SELF_REGISTRATION', True)
        if self.require_invite:
            self.fields['invite_code'].required = True
        allowed = getattr(settings, 'REGISTRATION_ALLOWED_EMAIL_DOMAINS', [])
        if allowed:
            self.fields['email'].help_text = ('Регистрация только с корпоративных доменов: '
                                              + ', '.join('@' + d for d in allowed))

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        # SEC-REG: ограничение по домену e-mail (боевой режим)
        allowed = getattr(settings, 'REGISTRATION_ALLOWED_EMAIL_DOMAINS', [])
        if allowed:
            domain = email.rsplit('@', 1)[-1] if '@' in email else ''
            if domain not in allowed:
                raise forms.ValidationError(
                    'Допустимы только адреса домена(ов): '
                    + ', '.join('@' + d for d in allowed))
        if User.objects.filter(username=email).exists() or User.objects.filter(email=email).exists():
            raise forms.ValidationError('Пользователь с таким e-mail уже зарегистрирован')
        return email

    def clean_invite_code(self):
        # SEC-REG: проверка кода приглашения (регистрация закрыта для посторонних)
        code = (self.cleaned_data.get('invite_code') or '').strip().upper()
        if not code:
            return ''
        user = User.objects.filter(role=User.STUDENT, invite_code=code).first()
        if user is None:
            raise forms.ValidationError('Неверный код приглашения. Получите его у администратора.')
        self.invite_user = user          # код одноразовый: привязываем к аккаунту
        return code

    def clean_password1(self):
        # SEC-PWD: серверная проверка политики паролей (мин. 8, без тривиальных)
        pwd = self.cleaned_data.get('password1', '')
        errors = validate_password_strength(pwd)
        if errors:
            raise forms.ValidationError(errors[0])
        return pwd

    def clean(self):
        cd = super().clean()
        if cd.get('password1') and cd.get('password1') != cd.get('password2'):
            self.add_error('password2', 'Пароли не совпадают')
        return cd

    def save(self):
        cd = self.cleaned_data
        # SEC-REG: при активации кода приглашения переносим ФИО из учётки,
        # созданной администратором (код одноразовый).
        preset = getattr(self, 'invite_user', None)
        full_name = cd['full_name'] or (preset.full_name if preset else '')
        user = User.objects.create_user(username=cd['email'], email=cd['email'],
                                        password=cd['password1'], role=User.STUDENT,
                                        full_name=full_name)
        if preset is not None:
            user.full_name = user.full_name or preset.full_name
            user.invite_code = ''
            user.save(update_fields=['invite_code', 'full_name'])
        return user


class DisciplineForm(forms.ModelForm):
    class Meta:
        model = Discipline
        fields = ['title', 'code', 'department', 'description']
        widgets = {
            # SEC-SIZE: лимиты длин на клиенте (серверная проверка — в clean_*)
            'title': forms.TextInput(attrs={'maxlength': 200}),
            'description': forms.Textarea(attrs={'rows': 3, 'maxlength': MAX_SHORT_LEN}),
        }

    def clean_title(self):
        return sanitize_text(self.cleaned_data.get('title'), 200)

    def clean_description(self):
        return sanitize_text(self.cleaned_data.get('description'), MAX_SHORT_LEN)


class VersionForm(OptimisticLockMixin, forms.ModelForm):
    """INT-2: оптимистичная блокировка — два преподавателя не перезапишут друг друга."""

    class Meta:
        model = UMKVersion
        fields = ['academic_year', 'semester', 't5', 't4', 't3']

    def clean(self):
        cd = super().clean()
        t5, t4, t3 = cd.get('t5'), cd.get('t4'), cd.get('t3')
        if None not in (t5, t4, t3) and not (t5 > t4 > t3):
            raise forms.ValidationError('Пороги должны убывать: «5» > «4» > «3»')
        return cd


class HoursCleanMixin:
    def clean_hours(self):
        cd = self.cleaned_data
        total = cd.get('total_hours', 0)
        parts = sum(cd.get(k, 0) or 0 for k in ('h_lecture', 'h_practice', 'h_lab', 'h_srs', 'h_control'))
        if parts != total:
            raise forms.ValidationError(
                f'Сумма частей ({parts} ч) должна равняться общему объёму ({total} ч).')
        return cd


class NormEntryForm(HoursCleanMixin, forms.ModelForm):
    class Meta:
        model = NormEntry
        fields = ['name', 'area', 'program_type', 'total_hours',
                  'h_lecture', 'h_practice', 'h_lab', 'h_srs', 'h_control', 'basis']

    def clean(self):
        super().clean()
        return self.clean_hours()


class CalculatorForm(forms.Form):
    total_hours = forms.IntegerField(label='Общий объём, ч', min_value=1)
    program_type = forms.ChoiceField(label='Вид программы', choices=PROGRAM_TYPES)
    r_lecture = forms.IntegerField(label='Лекции, %', initial=30, min_value=0, max_value=100)
    r_practice = forms.IntegerField(label='Практические, %', initial=35, min_value=0, max_value=100)
    r_lab = forms.IntegerField(label='Лабораторные, %', initial=15, min_value=0, max_value=100)
    r_srs = forms.IntegerField(label='СРС, %', initial=15, min_value=0, max_value=100)
    r_control = forms.IntegerField(label='Контроль, %', initial=5, min_value=0, max_value=100)

    def clean(self):
        cd = super().clean()
        s = sum(cd.get(k, 0) or 0 for k in ('r_lecture', 'r_practice', 'r_lab', 'r_srs', 'r_control'))
        if s == 0:
            raise forms.ValidationError('Сумма пропорций должна быть больше 0')
        return cd


class RPDForm(OptimisticLockMixin, HoursCleanMixin, forms.ModelForm):
    """INT-2: сохранение РПД отклоняется, если запись изменилась параллельно."""
    competencies = forms.ModelMultipleChoiceField(
        queryset=Competency.objects.all(), required=False, label='Компетенции',
        widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = RPD
        fields = ['file', 'annotation', 'goal', 'tasks', 'place', 'program_type',
                  'total_hours', 'zet', 'h_lecture', 'h_practice', 'h_lab', 'h_srs', 'h_control',
                  'control_form']

    def __init__(self, *args, version=None, **kwargs):
        self.version = version
        super().__init__(*args, **kwargs)
        if version:
            self.fields['competencies'].initial = version.competencies.all()

    def clean(self):
        super().clean()
        return self.clean_hours()

    def clean_file(self):
        f = self.cleaned_data.get('file')
        if f and hasattr(f, 'name'):
            err = _file_error(f, {'pdf', 'doc', 'docx'}, settings.MAX_UPLOAD_MB)
            if err:
                raise forms.ValidationError(err if 'формат' not in err else 'РПД: только PDF, DOC, DOCX')
        return f

    def save(self, commit=True):
        rpd = super().save(commit=commit)
        if self.version:
            self.version.competencies.set(self.cleaned_data.get('competencies') or [])
        return rpd


class MaterialForm(forms.ModelForm):
    class Meta:
        model = Material
        fields = ['title', 'kind', 'topic', 'description', 'file', 'url', 'order']

    def clean(self):
        cd = super().clean()
        if not cd.get('file') and not cd.get('url'):
            if not (self.instance and self.instance.file):
                raise forms.ValidationError('Загрузите файл или укажите внешнюю ссылку')
        return cd

    def clean_file(self):
        f = self.cleaned_data.get('file')
        if f and hasattr(f, 'name') and hasattr(f, 'size'):
            # SEC-FILE: расширение + размер + magic bytes (обход переименованием .exe → .pdf)
            err = _file_error(f, ALLOWED_EXT, settings.MAX_UPLOAD_MB)
            if err:
                raise forms.ValidationError(err)
        return f


class AssessmentForm(OptimisticLockMixin, forms.ModelForm):
    """INT-2: настройки теста/практики защищены от параллельной перезаписи."""

    class Meta:
        model = Assessment
        fields = ['kind', 'title', 'description', 'time_limit_min', 'attempts_limit',
                  'pass_percent', 'shuffle', 'show_answers', 'is_open']


class FOSItemForm(forms.ModelForm):
    competencies = forms.ModelMultipleChoiceField(
        queryset=Competency.objects.all(), required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = FOSItem
        fields = ['kind', 'text', 'reference_answer', 'criteria', 'competencies']
        widgets = {
            # SEC-XSS / SEC-SIZE: plain text, лимиты длин
            'text': forms.Textarea(attrs={'maxlength': MAX_TEXT_LEN}),
            'reference_answer': forms.Textarea(attrs={'maxlength': MAX_TEXT_LEN}),
            'criteria': forms.Textarea(attrs={'maxlength': MAX_SHORT_LEN}),
        }

    def _clean_plain(self, field, max_len=MAX_TEXT_LEN):
        value = self.cleaned_data.get(field)
        if value:
            self.cleaned_data[field] = sanitize_text(value, max_len)
        return value

    def clean_text(self):
        return self._clean_plain('text')

    def clean_reference_answer(self):
        return self._clean_plain('reference_answer')

    def clean_criteria(self):
        return self._clean_plain('criteria', MAX_SHORT_LEN)


class CompetencyForm(forms.ModelForm):
    class Meta:
        model = Competency
        fields = ['code', 'category', 'text']


class ImportForm(forms.Form):
    file = forms.FileField(label='Файл XLSX или CSV')

    def clean_file(self):
        f = self.cleaned_data['file']
        ext = f.name.rsplit('.', 1)[-1].lower()
        if ext not in ('xlsx', 'csv'):
            raise forms.ValidationError('Только XLSX или CSV')
        return f


class QuestionForm(forms.Form):
    """Универсальная форма вопроса: поля по типам показываются динамически (JS)."""
    qtype = forms.ChoiceField(label='Тип вопроса', choices=QUESTION_TYPES)
    text = forms.CharField(label='Текст вопроса', max_length=MAX_TEXT_LEN,
                           widget=forms.Textarea(attrs={'rows': 3, 'maxlength': MAX_TEXT_LEN}))
    points = forms.FloatField(label='Баллы', initial=1, min_value=0.1)
    competency = forms.ModelChoiceField(label='Компетенция', queryset=Competency.objects.all(), required=False)
    explanation = forms.CharField(label='Пояснение', required=False, max_length=MAX_SHORT_LEN,
                                  widget=forms.Textarea(attrs={'rows': 2, 'maxlength': MAX_SHORT_LEN}))
    essay_mode = forms.ChoiceField(label='Проверка эссе', required=False,
                                   choices=[('manual', 'Ручная преподавателем'), ('auto', 'Авто по ключевым словам')])
    options_text = forms.CharField(label='Варианты (по одному в строке)', required=False,
                                   widget=forms.Textarea(attrs={'rows': 4}))
    correct_single = forms.IntegerField(label='Номер правильного варианта (1…N)', required=False, min_value=1)
    correct_multiple = forms.CharField(label='Номера правильных через запятую (напр. 1,3)', required=False)
    tf_correct = forms.ChoiceField(label='Правильный ответ', required=False,
                                   choices=[('true', 'Верно'), ('false', 'Неверно')])
    references = forms.CharField(label='Эталоны ответа (по одному в строке)', required=False,
                                 widget=forms.Textarea(attrs={'rows': 3}))
    numeric_value = forms.FloatField(label='Правильное значение', required=False)
    numeric_tolerance = forms.FloatField(label='Допуск (±)', required=False, initial=0)
    pairs_text = forms.CharField(label='Пары «лево::право» (по одной в строке)', required=False,
                                 widget=forms.Textarea(attrs={'rows': 4}))
    ordering_text = forms.CharField(label='Элементы в правильном порядке (по одному в строке)', required=False,
                                    widget=forms.Textarea(attrs={'rows': 4}))
    keywords = forms.CharField(label='Ключевые слова (через ;)', required=False)
    essay_reference = forms.CharField(label='Эталонный ответ (для преподавателя)', required=False,
                                      widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, instance=None, **kwargs):
        self.instance = instance
        super().__init__(*args, **kwargs)
        if instance:
            d = instance.data or {}
            self.fields['qtype'].initial = instance.qtype
            self.fields['text'].initial = instance.text
            self.fields['points'].initial = instance.points
            self.fields['competency'].initial = instance.competency_id
            self.fields['explanation'].initial = instance.explanation
            self.fields['essay_mode'].initial = instance.essay_mode
            if instance.qtype in ('single', 'multiple'):
                self.fields['options_text'].initial = '\n'.join(o['text'] for o in d.get('options') or [])
                corr = d.get('correct') or []
                if instance.qtype == 'single' and corr:
                    self.fields['correct_single'].initial = corr[0]
                else:
                    self.fields['correct_multiple'].initial = ','.join(map(str, corr))
            elif instance.qtype == 'tf':
                self.fields['tf_correct'].initial = 'true' if d.get('correct') else 'false'
            elif instance.qtype == 'short':
                self.fields['references'].initial = '\n'.join(d.get('references') or [])
            elif instance.qtype == 'numeric':
                self.fields['numeric_value'].initial = d.get('value')
                self.fields['numeric_tolerance'].initial = d.get('tolerance', 0)
            elif instance.qtype == 'matching':
                self.fields['pairs_text'].initial = '\n'.join(f"{p['left']}::{p['right']}" for p in d.get('pairs') or [])
            elif instance.qtype == 'ordering':
                self.fields['ordering_text'].initial = '\n'.join(d.get('items') or [])
            elif instance.qtype == 'essay':
                self.fields['keywords'].initial = ';'.join(d.get('keywords') or [])
                self.fields['essay_reference'].initial = d.get('reference', '')

    @staticmethod
    def _lines(s):
        return [x.strip() for x in str(s or '').splitlines() if x.strip()]

    def clean(self):
        cd = super().clean()
        t = cd.get('qtype')
        data = {}
        if t in ('single', 'multiple'):
            opts = self._lines(cd.get('options_text'))
            if len(opts) < 2:
                self.add_error('options_text', 'Нужно минимум 2 варианта')
            data['options'] = [{'id': i + 1, 'text': x} for i, x in enumerate(opts)]
            if t == 'single':
                n = cd.get('correct_single')
                if not n or n > len(opts):
                    self.add_error('correct_single', 'Укажите номер варианта из списка')
                data['correct'] = [n] if n else []
            else:
                try:
                    idx = [int(x) for x in str(cd.get('correct_multiple') or '').replace(',', ' ').split()]
                except ValueError:
                    idx = []
                    self.add_error('correct_multiple', 'Только номера через запятую')
                if not idx or any(i < 1 or i > len(opts) for i in idx):
                    self.add_error('correct_multiple', 'Номера вне диапазона вариантов')
                data['correct'] = idx
        elif t == 'tf':
            if not cd.get('tf_correct'):
                self.add_error('tf_correct', 'Выберите верно/неверно')
            data['correct'] = cd.get('tf_correct') == 'true'
        elif t == 'short':
            refs = self._lines(cd.get('references'))
            if not refs:
                self.add_error('references', 'Укажите хотя бы один эталон')
            data['references'] = refs
        elif t == 'numeric':
            if cd.get('numeric_value') is None:
                self.add_error('numeric_value', 'Укажите значение')
            data = {'value': cd.get('numeric_value'), 'tolerance': cd.get('numeric_tolerance') or 0}
        elif t == 'matching':
            pairs = []
            for line in self._lines(cd.get('pairs_text')):
                if '::' not in line:
                    self.add_error('pairs_text', f'Строка без «::» — {line}')
                    continue
                left, right = line.split('::', 1)
                pairs.append({'left': left.strip(), 'right': right.strip()})
            if len(pairs) < 2:
                self.add_error('pairs_text', 'Нужно минимум 2 пары')
            data['pairs'] = pairs
        elif t == 'ordering':
            items = self._lines(cd.get('ordering_text'))
            if len(items) < 2:
                self.add_error('ordering_text', 'Нужно минимум 2 элемента')
            data['items'] = items
        elif t == 'essay':
            kws = [x.strip() for x in str(cd.get('keywords') or '').replace(',', ';').split(';') if x.strip()]
            mode = cd.get('essay_mode') or 'manual'
            if mode == 'auto' and not kws:
                self.add_error('keywords', 'Для автопроверки нужны ключевые слова')
            data = {'keywords': kws, 'reference': cd.get('essay_reference') or ''}
            cd['essay_mode'] = mode
        cd['data'] = data
        return cd

    def save(self, version):
        cd = self.cleaned_data
        q = self.instance or Question(version=version)
        q.version = version
        q.qtype = cd['qtype']
        # SEC-XSS / SEC-SIZE: plain text без HTML, ограничение длины
        q.text = sanitize_text(cd['text'], MAX_TEXT_LEN)
        q.points = cd['points']
        q.competency = cd.get('competency')
        q.data = {k: (sanitize_text(v, MAX_TEXT_LEN) if isinstance(v, str) else v)
                  for k, v in (cd['data'] or {}).items()}
        q.essay_mode = cd.get('essay_mode') or 'manual'
        q.explanation = sanitize_text(cd.get('explanation') or '', MAX_SHORT_LEN)
        q.save()
        return q
