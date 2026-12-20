# -*- coding: utf-8 -*-
"""Модели данных MVP «УМК» — по разделу 5 ТЗ 1.1."""
import secrets

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone


class User(AbstractUser):
    TEACHER = 'teacher'
    STUDENT = 'student'
    ROLE_CHOICES = [(TEACHER, 'Преподаватель'), (STUDENT, 'Студент')]
    role = models.CharField('Роль', max_length=10, choices=ROLE_CHOICES, default=STUDENT)
    full_name = models.CharField('ФИО', max_length=200, blank=True)
    # SEC-REG: код приглашения для саморегистрации студента в закрытом режиме.
    # Выдаётся администратором (см. /admin/ или manage.py gen_invite). Пусто = не задан.
    invite_code = models.CharField('Код приглашения (регистрация)', max_length=32,
                                   blank=True, db_index=True)

    @property
    def is_teacher(self):
        return self.role == self.TEACHER

    @property
    def is_student(self):
        return self.role == self.STUDENT

    def display_name(self):
        return self.full_name or self.username


PROGRAM_TYPES = [
    ('pk', 'Повышение квалификации'),
    ('pp', 'Профессиональная переподготовка'),
    ('general', 'Общеобразовательный курс'),
]
PROGRAM_MIN_HOURS = {'pk': 16, 'pp': 250, 'general': 0}


class NormEntry(models.Model):
    """Справочник типовых дисциплин и норм трудоёмкости (NORM)."""
    name = models.CharField('Название дисциплины', max_length=200)
    area = models.CharField('Область', max_length=120, blank=True)
    program_type = models.CharField('Вид программы', max_length=10, choices=PROGRAM_TYPES, default='pk')
    total_hours = models.PositiveIntegerField('Всего часов')
    h_lecture = models.PositiveIntegerField('Лекции', default=0)
    h_practice = models.PositiveIntegerField('Практические', default=0)
    h_lab = models.PositiveIntegerField('Лабораторные', default=0)
    h_srs = models.PositiveIntegerField('СРС', default=0)
    h_control = models.PositiveIntegerField('Контроль', default=0)
    basis = models.CharField('Основание нормы', max_length=300, blank=True)
    is_preset = models.BooleanField('Предзаданная', default=False)
    is_archived = models.BooleanField('В архиве', default=False)

    class Meta:
        verbose_name = 'Норма трудоёмкости'
        verbose_name_plural = 'Справочник норм трудоёмкости'
        ordering = ['name']

    def __str__(self):
        return f'{self.name} ({self.total_hours} ч)'

    def breakdown(self):
        return dict(total=self.total_hours, lecture=self.h_lecture, practice=self.h_practice,
                    lab=self.h_lab, srs=self.h_srs, control=self.h_control)


INVITE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # без похожих символов (0/O, 1/I)
INVITE_LEN = 8


def gen_invite_code():
    """Генерирует уникальный код приглашения с проверкой коллизий в БД.

    `secrets.choice` по стойкому алфавиту (36^8 ≈ 2.8·10^12 вариантов); перед
    возвратом проверяется отсутствие кода в таблице — при коллизии генерация
    повторяется. Поле invite_code имеет unique=True, поэтому гонка двух
    одновременных генераций всё равно отсекается на уровне БД.
    """
    for _ in range(100):
        code = ''.join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_LEN))
        if not Discipline.objects.filter(invite_code=code).exists():
            return code
    raise RuntimeError('Не удалось сгенерировать уникальный код приглашения')


class DisciplineQuerySet(models.QuerySet):
    """DISC-6: по умолчанию скрыты дисциплины, помещённые в корзину (deleted_at)."""

    def alive(self):
        return self.filter(deleted_at__isnull=True)

    def trash(self):
        return self.filter(deleted_at__isnull=False)


class Discipline(models.Model):
    objects = DisciplineQuerySet.as_manager()

    title = models.CharField('Название', max_length=200)
    code = models.CharField('Шифр', max_length=30, blank=True)
    department = models.CharField('Кафедра', max_length=200, blank=True)
    description = models.TextField('Описание', blank=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='disciplines',
                              verbose_name='Преподаватель')
    invite_code = models.CharField('Код приглашения', max_length=16, unique=True, default=gen_invite_code)
    is_archived = models.BooleanField('Архивная', default=False)
    deleted_at = models.DateTimeField('Удалена (корзина)', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField('Изменена', auto_now=True)

    class Meta:
        verbose_name = 'Дисциплина'
        verbose_name_plural = 'Дисциплины'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['owner', 'deleted_at'], name='idx_disc_owner_alive'),
        ]

    def __str__(self):
        return self.title

    def published_version(self):
        return self.versions.filter(status=UMKVersion.PUBLISHED).first()

    def active_version(self):
        """Версия для редактирования: опубликованная, иначе свежий черновик."""
        return (self.versions.filter(status=UMKVersion.PUBLISHED).first()
                or self.versions.filter(status=UMKVersion.DRAFT).order_by('-created_at').first())

    def has_results(self):
        return Attempt.objects.filter(version__discipline=self).exists()

    def soft_delete(self):
        """DISC-6: помещение в корзину вместо немедленного удаления.

        Код приглашения освобождается (иначе студент мог бы присоединиться к
        удалённой дисциплине по старому коду). Для сохранения уникальности поля
        invite_code (unique=True) используется служебное значение 'TRASH-<id>' —
        оно никогда не совпадёт с пользовательским кодом из A-Z/2-9.
        Полное удаление — только через purge() из корзины.
        """
        self.deleted_at = timezone.now()
        self.save(update_fields=['deleted_at'])  # гарантируем наличие pk
        self.invite_code = f'TRASH-{self.pk}'
        self.save(update_fields=['invite_code'])

    def restore(self):
        """Восстановление из корзины с генерацией нового уникального кода."""
        self.deleted_at = None
        self.invite_code = gen_invite_code()
        self.save(update_fields=['deleted_at', 'invite_code'])

    def purge(self):
        """Безвозвратное удаление (только из корзины, после подтверждения)."""
        self.delete()


class UMKVersion(models.Model):
    DRAFT = 'draft'
    PUBLISHED = 'published'
    ARCHIVED = 'archived'
    STATUS_CHOICES = [(DRAFT, 'Черновик'), (PUBLISHED, 'Опубликована'), (ARCHIVED, 'Архив')]

    discipline = models.ForeignKey(Discipline, on_delete=models.CASCADE, related_name='versions')
    academic_year = models.CharField('Учебный год', max_length=9, default='2026/2027')
    semester = models.PositiveSmallIntegerField('Семестр', default=1)
    status = models.CharField('Статус', max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    t5 = models.PositiveSmallIntegerField('Порог «5», %', default=85)
    t4 = models.PositiveSmallIntegerField('Порог «4», %', default=70)
    t3 = models.PositiveSmallIntegerField('Порог «3», %', default=55)
    competencies = models.ManyToManyField('Competency', blank=True, verbose_name='Компетенции')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField('Изменена', auto_now=True)

    class Meta:
        verbose_name = 'Версия УМК'
        verbose_name_plural = 'Версии УМК'
        ordering = ['-created_at']
        constraints = [
            # DISC-3: на уровне БД не более одной опубликованной версии на дисциплину.
            # Даже при гонке двух одновременных публикаций вторая попытка получит
            # IntegrityError (транзакция откатится целиком).
            models.UniqueConstraint(fields=['discipline'], condition=models.Q(status='published'),
                                    name='uniq_one_published_per_discipline'),
        ]
        indexes = [
            models.Index(fields=['discipline', 'status'], name='idx_version_disc_status'),
        ]

    def __str__(self):
        return f'{self.discipline.title} · {self.academic_year}, сем. {self.semester}'

    def grade_for(self, percent):
        if percent is None:
            return None
        if percent >= self.t5:
            return 5
        if percent >= self.t4:
            return 4
        if percent >= self.t3:
            return 3
        return 2

    def publish(self):
        """DISC-3: атомарная публикация.

        Архивирование прежней опубликованной версии и публикация новой выполняются
        в одной транзакции с блокировкой строк версий дисциплины: при любом сбое
        обе операции откатываются, и состояние «две опубликованные версии»
        невозможно.
        """
        with transaction.atomic():
            locked = list(UMKVersion.objects.select_for_update().filter(discipline_id=self.discipline_id))
            self.discipline.versions.filter(status=self.PUBLISHED).exclude(pk=self.pk) \
                .update(status=self.ARCHIVED)
            dupes = [v for v in locked if v.status == self.PUBLISHED and v.pk != self.pk]
            if dupes:  # страховка на случай рассинхронизации данных
                UMKVersion.objects.filter(pk__in=[v.pk for v in dupes]).update(status=self.ARCHIVED)
            self.status = self.PUBLISHED
            self.save(update_fields=['status'])


class Enrollment(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='enrollments')
    discipline = models.ForeignKey(Discipline, on_delete=models.CASCADE, related_name='enrollments')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'discipline'], name='uniq_enrollment'),
        ]
        verbose_name = 'Зачисление'
        verbose_name_plural = 'Зачисления'


class Competency(models.Model):
    CATEGORY_CHOICES = [('UK', 'Универсальная (УК)'), ('OPK', 'Общепрофессиональная (ОПК)'),
                        ('PK', 'Профессиональная (ПК)')]
    code = models.CharField('Код', max_length=20, unique=True)
    category = models.CharField('Категория', max_length=5, choices=CATEGORY_CHOICES, default='PK')
    text = models.TextField('Формулировка')

    class Meta:
        verbose_name = 'Компетенция'
        verbose_name_plural = 'Справочник компетенций'
        ordering = ['code']

    def __str__(self):
        return self.code


CONTROL_FORMS = [('zachet', 'Зачёт'), ('zachet_ocenka', 'Зачёт с оценкой'), ('exam', 'Экзамен')]


class RPD(models.Model):
    """Рабочая программа дисциплины: файл + структурированные поля (RPD, NORM)."""
    CONFLICT_MSG = ('РПД была изменена в другой сессии (сохранение отменено, чтобы не '
                    'перезаписать чужие правки). Обновите страницу и повторите изменения.')

    version = models.OneToOneField(UMKVersion, on_delete=models.CASCADE, related_name='rpd')
    file = models.FileField('Файл РПД', upload_to='rpd/', blank=True, null=True)
    file_updated = models.DateTimeField('Файл обновлён', blank=True, null=True)
    annotation = models.TextField('Аннотация', blank=True)
    goal = models.TextField('Цель', blank=True)
    tasks = models.TextField('Задачи', blank=True)
    place = models.TextField('Место в образовательной программе', blank=True)
    program_type = models.CharField('Вид программы', max_length=10, choices=PROGRAM_TYPES, default='pk')
    total_hours = models.PositiveIntegerField('Всего часов', default=0)
    zet = models.DecimalField('ЗЕТ (справочно)', max_digits=5, decimal_places=2, blank=True, null=True)
    h_lecture = models.PositiveIntegerField('Лекции (теория)', default=0)
    h_practice = models.PositiveIntegerField('Практические', default=0)
    h_lab = models.PositiveIntegerField('Лабораторные', default=0)
    h_srs = models.PositiveIntegerField('СРС', default=0)
    h_control = models.PositiveIntegerField('Контроль (аттестация)', default=0)
    control_form = models.CharField('Форма контроля', max_length=15, choices=CONTROL_FORMS, default='zachet')
    updated_at = models.DateTimeField('Изменена', auto_now=True)  # оптимистичная блокировка (INT-2)

    class Meta:
        verbose_name = 'РПД'
        verbose_name_plural = 'РПД'

    def __str__(self):
        return f'РПД: {self.version}'

    def hours_sum(self):
        return self.h_lecture + self.h_practice + self.h_lab + self.h_srs + self.h_control

    def apply_norm(self, norm: NormEntry):
        self.program_type = norm.program_type
        self.total_hours = norm.total_hours
        self.h_lecture, self.h_practice = norm.h_lecture, norm.h_practice
        self.h_lab, self.h_srs, self.h_control = norm.h_lab, norm.h_srs, norm.h_control
        self.save()


MATERIAL_KINDS = [('lectures', 'Сборник лекций'), ('manual', 'Учебное пособие'),
                  ('textbook', 'Учебник'), ('presentation', 'Презентация'), ('other', 'Иное')]


class Material(models.Model):
    version = models.ForeignKey(UMKVersion, on_delete=models.CASCADE, related_name='materials')
    title = models.CharField('Название', max_length=250)
    kind = models.CharField('Вид', max_length=15, choices=MATERIAL_KINDS, default='lectures')
    topic = models.CharField('Тема/модуль', max_length=150, blank=True)
    description = models.TextField('Описание', blank=True)
    file = models.FileField('Файл', upload_to='materials/', blank=True, null=True)
    url = models.URLField('Внешняя ссылка', blank=True)
    order = models.PositiveIntegerField('Порядок', default=0)

    class Meta:
        verbose_name = 'Учебный материал'
        verbose_name_plural = 'Учебные материалы'
        ordering = ['order', 'id']
        indexes = [
            models.Index(fields=['version', 'order'], name='idx_material_version_order'),
        ]

    def __str__(self):
        return self.title

    def is_pdf(self):
        return bool(self.file) and self.file.name.lower().endswith('.pdf')


QUESTION_TYPES = [
    ('single', 'Одиночный выбор'),
    ('multiple', 'Множественный выбор'),
    ('tf', 'Верно/неверно'),
    ('short', 'Короткий текстовый ответ'),
    ('numeric', 'Числовой ответ'),
    ('matching', 'Соответствие'),
    ('ordering', 'Порядок'),
    ('essay', 'Развёрнутый ответ (эссе)'),
]
QT_LABELS = dict(QUESTION_TYPES)


class Question(models.Model):
    """Вопрос банка версии УМК.

    data (JSON) по типам:
      single/multiple: {"options": [{"id": 1, "text": "..."}], "correct": [1] или [1,3]}
      tf:              {"correct": true}
      short:           {"references": ["эталон1", "эталон2"]}
      numeric:         {"value": 3.14, "tolerance": 0.01}
      matching:        {"pairs": [{"left": "A", "right": "1"}]}
      ordering:        {"items": ["шаг1", "шаг2"]}  (в правильном порядке)
      essay:           {"keywords": ["слово1"], "reference": "эталонный ответ"}
    """
    version = models.ForeignKey(UMKVersion, on_delete=models.CASCADE, related_name='questions')
    qtype = models.CharField('Тип', max_length=10, choices=QUESTION_TYPES)
    text = models.TextField('Текст вопроса')
    points = models.FloatField('Баллы', default=1)
    competency = models.ForeignKey(Competency, on_delete=models.SET_NULL, blank=True, null=True,
                                   verbose_name='Компетенция')
    data = models.JSONField('Данные', default=dict)
    essay_mode = models.CharField('Проверка эссе', max_length=6,
                                  choices=[('auto', 'Авто по ключевым словам'), ('manual', 'Ручная')],
                                  default='manual')
    explanation = models.TextField('Пояснение', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Вопрос'
        verbose_name_plural = 'Банк вопросов'
        ordering = ['id']
        indexes = [
            models.Index(fields=['version'], name='idx_question_version'),
            models.Index(fields=['version', 'qtype'], name='idx_question_version_type'),
        ]

    def __str__(self):
        return f'[{QT_LABELS[self.qtype]}] {self.text[:60]}'

    def needs_manual_review(self):
        return self.qtype == 'essay' and self.essay_mode == 'manual'


class Assessment(models.Model):
    """Тест или практика (единый движок, TEST)."""
    KIND_CHOICES = [('test', 'Тест'), ('practice', 'Практика')]
    version = models.ForeignKey(UMKVersion, on_delete=models.CASCADE, related_name='assessments')
    kind = models.CharField('Вид', max_length=10, choices=KIND_CHOICES, default='test')
    title = models.CharField('Название', max_length=250)
    description = models.TextField('Описание', blank=True)
    time_limit_min = models.PositiveIntegerField('Время, мин (0 — без ограничения)', default=0)
    attempts_limit = models.PositiveIntegerField('Число попыток (0 — без ограничений)', default=1)
    pass_percent = models.PositiveSmallIntegerField('Проходной балл, %', default=55)
    shuffle = models.BooleanField('Перемешивать вопросы и варианты', default=True)
    show_answers = models.BooleanField('Показывать правильные ответы после завершения', default=False)
    is_open = models.BooleanField('Открыт для студентов', default=True)
    questions = models.ManyToManyField(Question, through='AssessmentQuestion', related_name='assessments')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField('Изменена', auto_now=True)  # оптимистичная блокировка (INT-2)

    class Meta:
        verbose_name = 'Оценочный материал'
        verbose_name_plural = 'Тесты и практики'
        ordering = ['id']
        indexes = [
            models.Index(fields=['version', 'is_open'], name='idx_assess_version_open'),
        ]

    def __str__(self):
        return self.title

    def ordered_questions(self):
        return [aq.question for aq in self.assessment_questions.select_related('question').order_by('order')]

    def max_points(self):
        return sum(q.points for q in self.ordered_questions())


class AssessmentQuestion(models.Model):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name='assessment_questions')
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    order = models.PositiveIntegerField('Порядок', default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['assessment', 'question'], name='uniq_assessment_question'),
        ]
        ordering = ['order', 'id']


FOS_KINDS = [('exam', 'Экзаменационный/зачётный вопрос'), ('case', 'Кейс'), ('task', 'Задача')]


class FOSItem(models.Model):
    version = models.ForeignKey(UMKVersion, on_delete=models.CASCADE, related_name='fos_items')
    kind = models.CharField('Вид', max_length=10, choices=FOS_KINDS, default='exam')
    text = models.TextField('Текст')
    reference_answer = models.TextField('Эталон ответа', blank=True)
    criteria = models.TextField('Критерии оценивания', blank=True)
    competencies = models.ManyToManyField(Competency, blank=True, verbose_name='Компетенции')

    class Meta:
        verbose_name = 'Запись ФОС'
        verbose_name_plural = 'Банк ФОС'
        ordering = ['id']

    def __str__(self):
        return self.text[:60]


class Attempt(models.Model):
    IN_PROGRESS = 'in_progress'
    PENDING = 'pending_review'
    FINISHED = 'finished'
    STATUS_CHOICES = [(IN_PROGRESS, 'Идёт'), (PENDING, 'Ожидает проверки'), (FINISHED, 'Завершена')]

    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='attempts')
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name='attempts')
    version = models.ForeignKey(UMKVersion, on_delete=models.SET_NULL, null=True, related_name='attempts')
    paper = models.JSONField('Вариант (порядок вопросов/вариантов)', default=list)
    started_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField('Дедлайн', blank=True, null=True)
    finished_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField('Статус', max_length=15, choices=STATUS_CHOICES, default=IN_PROGRESS)
    score = models.FloatField('Баллы', default=0)
    max_points = models.FloatField('Максимум', default=0)
    percent = models.FloatField('Процент', blank=True, null=True)
    grade = models.PositiveSmallIntegerField('Оценка', blank=True, null=True)
    passed = models.BooleanField('Зачтено', blank=True, null=True)

    class Meta:
        verbose_name = 'Попытка'
        verbose_name_plural = 'Попытки'
        ordering = ['-started_at']
        constraints = [
            # Одна незавершённая попытка на связку студент+тест (защита от двойного старта)
            models.UniqueConstraint(fields=['student', 'assessment'],
                                    condition=models.Q(status='in_progress'),
                                    name='uniq_inprogress_attempt'),
        ]
        indexes = [
            # Журнал/статистика: попытки студента, попытки теста, проверка лимита попыток
            models.Index(fields=['student', 'assessment'], name='idx_attempt_student_assess'),
            models.Index(fields=['assessment', 'status'], name='idx_attempt_assess_status'),
            models.Index(fields=['version', 'student'], name='idx_attempt_version_student'),
        ]

    def is_expired(self):
        return bool(self.deadline) and timezone.now() >= self.deadline

    def seconds_left(self):
        if not self.deadline:
            return None
        return max(0, int((self.deadline - timezone.now()).total_seconds()))


class AttemptAnswer(models.Model):
    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    answer = models.JSONField('Ответ студента', blank=True, null=True)
    auto_score = models.FloatField(blank=True, null=True)
    manual_score = models.FloatField(blank=True, null=True)
    comment = models.TextField('Комментарий преподавателя', blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['attempt', 'question'], name='uniq_attempt_question'),
        ]
        indexes = [
            # Проверка эссе: ответы, ожидающие ручной оценки
            models.Index(fields=['attempt', 'manual_score'], name='idx_answer_attempt_manual'),
        ]

    def final_score(self):
        if self.question.needs_manual_review():
            return self.manual_score
        return self.auto_score
