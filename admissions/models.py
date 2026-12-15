"""
Admissions data models (Unit 2).

AcademicSession  -> the school year applicants are applying for (e.g. 2026/2027)
GradeLevel       -> a grade/class level (e.g. Grade 7)
ClassStream      -> an arm of a grade (e.g. Grade 7 · Diamond)
Applicant        -> one admission application with documents and status
ApplicationStatusLog -> audit trail of every status change
"""
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import IntegrityError, models, transaction
from django.db.models import F, Q
from django.utils import timezone

from .signals import applicant_enrolled
from .validators import (
    DOCUMENT_EXTENSIONS,
    DOCUMENT_MAX_MB,
    PHOTO_EXTENSIONS,
    PHOTO_MAX_MB,
    MaxFileSizeValidator,
    birth_certificate_upload_to,
    passport_upload_to,
    transcript_upload_to,
)

MAX_NUMBER_RETRIES = 5


class InvalidStatusTransition(ValidationError):
    """Raised when an applicant status change is not allowed."""


def _next_sequence(model, field, prefix):
    """
    Return the next sequence number for values like `<prefix>0001`.

    Numbers are zero-padded, so ordering the strings descending gives the
    highest existing number. A unique constraint on the field backs this up;
    callers retry on IntegrityError in the rare case of a race.
    """
    last = (
        model.objects.filter(**{f'{field}__startswith': prefix})
        .order_by(f'-{field}')
        .values_list(field, flat=True)
        .first()
    )
    if not last:
        return 1
    try:
        return int(last[len(prefix):]) + 1
    except ValueError:
        return model.objects.filter(**{f'{field}__startswith': prefix}).count() + 1


# ---------------------------------------------------------------------------
# Academic structure
# ---------------------------------------------------------------------------

class AcademicSession(models.Model):
    name = models.CharField(max_length=20, unique=True, help_text='e.g. 2026/2027')
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(
        default=False,
        help_text='Only one session can be current. Setting this unsets the others.',
    )
    admissions_open = models.BooleanField(
        default=False,
        help_text='Whether the public admission form accepts applications for this session.',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-start_date']
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gt=F('start_date')),
                name='session_end_after_start',
            ),
            models.UniqueConstraint(
                fields=['is_current'],
                condition=Q(is_current=True),
                name='unique_current_session',
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            raise ValidationError({'end_date': 'End date must be after the start date.'})

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.is_current:
                # Unset any other current session first so the unique constraint holds.
                AcademicSession.objects.exclude(pk=self.pk).filter(is_current=True).update(
                    is_current=False
                )
            super().save(*args, **kwargs)

    @classmethod
    def get_current(cls):
        return cls.objects.filter(is_current=True).first()


class GradeLevel(models.Model):
    name = models.CharField(max_length=50, unique=True, help_text='e.g. Grade 7')
    code = models.CharField(max_length=10, unique=True, help_text='Short code, e.g. G7')
    order = models.PositiveSmallIntegerField(default=0, help_text='Controls display order.')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class ClassStream(models.Model):
    grade_level = models.ForeignKey(
        GradeLevel, on_delete=models.CASCADE, related_name='streams'
    )
    name = models.CharField(max_length=50, help_text='e.g. Diamond, Gold')
    capacity = models.PositiveSmallIntegerField(default=30)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['grade_level__order', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['grade_level', 'name'], name='unique_stream_per_grade'
            ),
        ]

    def __str__(self):
        return f'{self.grade_level.name} · {self.name}'


# ---------------------------------------------------------------------------
# Applicant
# ---------------------------------------------------------------------------

class Applicant(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        UNDER_REVIEW = 'under_review', 'Under Review'
        INTERVIEW_SCHEDULED = 'interview_scheduled', 'Interview Scheduled'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        WAITLISTED = 'waitlisted', 'Waitlisted'

    class Gender(models.TextChoices):
        MALE = 'male', 'Male'
        FEMALE = 'female', 'Female'

    class Relationship(models.TextChoices):
        FATHER = 'father', 'Father'
        MOTHER = 'mother', 'Mother'
        GUARDIAN = 'guardian', 'Guardian'
        OTHER = 'other', 'Other'

    class Source(models.TextChoices):
        ONLINE = 'online', 'Online'
        FRONT_DESK = 'front_desk', 'Front Desk'

    # Which status changes are allowed from each status.
    ALLOWED_TRANSITIONS = {
        Status.PENDING: {Status.UNDER_REVIEW, Status.REJECTED},
        Status.UNDER_REVIEW: {
            Status.INTERVIEW_SCHEDULED,
            Status.APPROVED,
            Status.REJECTED,
            Status.WAITLISTED,
        },
        Status.INTERVIEW_SCHEDULED: {
            Status.UNDER_REVIEW,
            Status.APPROVED,
            Status.REJECTED,
            Status.WAITLISTED,
        },
        Status.WAITLISTED: {Status.UNDER_REVIEW, Status.APPROVED, Status.REJECTED},
        Status.REJECTED: {Status.UNDER_REVIEW},  # allows re-opening on appeal
        Status.APPROVED: set(),  # final; enrollment happens in Unit 6
    }

    # CSS badge keys used by the UI kit (sh-badge-<key>).
    STATUS_BADGES = {
        Status.PENDING: 'pending',
        Status.UNDER_REVIEW: 'review',
        Status.INTERVIEW_SCHEDULED: 'interview',
        Status.APPROVED: 'approved',
        Status.REJECTED: 'rejected',
        Status.WAITLISTED: 'waitlisted',
    }

    # --- Identifiers ---
    application_number = models.CharField(
        max_length=30, unique=True, editable=False,
        help_text='Generated automatically, e.g. BFA-2026-0001.',
    )
    public_id = models.UUIDField(
        default=uuid.uuid4, unique=True, editable=False,
        help_text='Unguessable ID for public status links.',
    )
    student_id = models.CharField(
        max_length=30, unique=True, null=True, blank=True, editable=False,
        help_text='Generated automatically when the application is approved.',
    )

    # --- Application ---
    session = models.ForeignKey(
        AcademicSession, on_delete=models.PROTECT, related_name='applicants'
    )
    grade_level = models.ForeignKey(
        GradeLevel, on_delete=models.PROTECT, related_name='applicants',
        verbose_name='grade applying for',
    )
    assigned_stream = models.ForeignKey(
        ClassStream, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='applicants',
    )
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.ONLINE)

    # --- Student personal info ---
    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    date_of_birth = models.DateField()
    gender = models.CharField(max_length=10, choices=Gender.choices)
    nationality = models.CharField(max_length=60, blank=True)
    home_address = models.TextField()
    medical_notes = models.TextField(
        blank=True, help_text='Allergies, conditions or special needs.'
    )

    # --- Guardian ---
    guardian_full_name = models.CharField(max_length=160)
    guardian_relationship = models.CharField(max_length=20, choices=Relationship.choices)
    guardian_phone = models.CharField(max_length=30)
    guardian_email = models.EmailField()
    guardian_occupation = models.CharField(max_length=100, blank=True)
    guardian_address = models.TextField(blank=True, help_text='Leave blank if same as student.')

    # --- Previous school ---
    previous_school_name = models.CharField(max_length=160, blank=True)
    previous_school_last_class = models.CharField(max_length=60, blank=True)

    # --- Documents (required by the public form in Unit 3; optional here for admin/front desk) ---
    passport_photo = models.ImageField(
        upload_to=passport_upload_to, blank=True,
        validators=[
            FileExtensionValidator(PHOTO_EXTENSIONS),
            MaxFileSizeValidator(PHOTO_MAX_MB),
        ],
    )
    birth_certificate = models.FileField(
        upload_to=birth_certificate_upload_to, blank=True,
        validators=[
            FileExtensionValidator(DOCUMENT_EXTENSIONS),
            MaxFileSizeValidator(DOCUMENT_MAX_MB),
        ],
    )
    transcript = models.FileField(
        upload_to=transcript_upload_to, blank=True,
        validators=[
            FileExtensionValidator(DOCUMENT_EXTENSIONS),
            MaxFileSizeValidator(DOCUMENT_MAX_MB),
        ],
    )

    # --- Status & decision ---
    status = models.CharField(
        max_length=30, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    interview_at = models.DateTimeField(null=True, blank=True)
    decision_at = models.DateTimeField(null=True, blank=True, editable=False)
    enrolled_at = models.DateTimeField(
        null=True, blank=True, editable=False,
        help_text='Timestamp when the approved applicant was handed over as an active student.',
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['session', 'status'], name='applicant_session_status_idx'),
            models.Index(fields=['grade_level'], name='applicant_grade_idx'),
        ]

    def __str__(self):
        return f'{self.application_number} — {self.full_name}'

    # --- Display helpers ---
    @property
    def full_name(self):
        return ' '.join(p for p in [self.first_name, self.middle_name, self.last_name] if p)

    @property
    def status_badge(self):
        """CSS key for the sh-badge-<key> status pill."""
        return self.STATUS_BADGES.get(self.status, 'pending')

    @property
    def is_enrolled(self):
        return self.enrolled_at is not None

    @property
    def age(self):
        if not self.date_of_birth:
            return None
        today = timezone.localdate()
        dob = self.date_of_birth
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    def clean(self):
        if self.date_of_birth and self.date_of_birth >= timezone.localdate():
            raise ValidationError({'date_of_birth': 'Date of birth must be in the past.'})
        if (
            self.assigned_stream_id
            and self.grade_level_id
            and self.assigned_stream.grade_level_id != self.grade_level_id
        ):
            raise ValidationError(
                {'assigned_stream': 'Stream must belong to the grade being applied for.'}
            )

    # --- Number generation ---
    def _session_year(self):
        return self.session.start_date.year

    def _build_application_number(self):
        prefix = f'{settings.ADMISSION_REF_PREFIX}-{self._session_year()}-'
        return f'{prefix}{_next_sequence(Applicant, "application_number", prefix):04d}'

    def _build_student_id(self):
        prefix = f'{settings.STUDENT_ID_PREFIX}/{self._session_year()}/'
        return f'{prefix}{_next_sequence(Applicant, "student_id", prefix):04d}'

    def save(self, *args, **kwargs):
        if not self._state.adding or self.application_number:
            return super().save(*args, **kwargs)

        # New application: generate a reference number and log the submission.
        for attempt in range(MAX_NUMBER_RETRIES):
            self.application_number = self._build_application_number()
            try:
                with transaction.atomic():
                    super().save(*args, **kwargs)
                    ApplicationStatusLog.objects.create(
                        applicant=self,
                        from_status='',
                        to_status=self.status,
                        note='Application submitted.',
                    )
                return
            except IntegrityError:
                # Another application took this number at the same moment; try the next one.
                self.application_number = ''
                if attempt == MAX_NUMBER_RETRIES - 1:
                    raise

    # --- Status workflow ---
    def can_transition_to(self, new_status):
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    def allowed_next_statuses(self):
        return [s for s in self.Status if s in self.ALLOWED_TRANSITIONS.get(self.status, set())]

    def transition_to(self, new_status, *, by=None, note='', interview_at=None, stream=None):
        """
        Move the application to `new_status`, recording an audit log entry.

        - INTERVIEW_SCHEDULED requires `interview_at`.
        - APPROVED / REJECTED set `decision_at`.
        - APPROVED generates a unique Student ID and can assign a class stream.
        Raises InvalidStatusTransition / ValidationError when not allowed.
        """
        new_status = self.Status(new_status)

        with transaction.atomic():
            # Lock the row and re-read the latest status to avoid double-processing.
            Applicant.objects.select_for_update().filter(pk=self.pk).exists()
            self.refresh_from_db(fields=['status', 'student_id'])

            old_status = self.status
            if not self.can_transition_to(new_status):
                raise InvalidStatusTransition(
                    f'Cannot change status from "{self.get_status_display()}" '
                    f'to "{new_status.label}".',
                    code='invalid_transition',
                )

            update_fields = ['status', 'updated_at']

            if new_status == self.Status.INTERVIEW_SCHEDULED:
                if not interview_at:
                    raise ValidationError(
                        {'interview_at': 'An interview date and time is required.'}
                    )
                self.interview_at = interview_at
                update_fields.append('interview_at')

            if stream is not None:
                if stream.grade_level_id != self.grade_level_id:
                    raise ValidationError(
                        {'assigned_stream': 'Stream must belong to the grade being applied for.'}
                    )
                self.assigned_stream = stream
                update_fields.append('assigned_stream')

            if new_status in (self.Status.APPROVED, self.Status.REJECTED):
                self.decision_at = timezone.now()
                update_fields.append('decision_at')

            self.status = new_status

            if new_status == self.Status.APPROVED and not self.student_id:
                self._save_with_student_id(update_fields)
            else:
                self.save(update_fields=update_fields)

            return ApplicationStatusLog.objects.create(
                applicant=self,
                from_status=old_status,
                to_status=new_status,
                note=note,
                changed_by=by,
            )

    def _save_with_student_id(self, update_fields):
        fields = update_fields + ['student_id']
        for attempt in range(MAX_NUMBER_RETRIES):
            self.student_id = self._build_student_id()
            try:
                with transaction.atomic():
                    self.save(update_fields=fields)
                return
            except IntegrityError:
                self.student_id = None
                if attempt == MAX_NUMBER_RETRIES - 1:
                    raise

    # Convenience shortcuts used by admin actions and (later) the review drawer.
    def mark_under_review(self, by=None, note=''):
        return self.transition_to(self.Status.UNDER_REVIEW, by=by, note=note)

    def schedule_interview(self, interview_at, by=None, note=''):
        return self.transition_to(
            self.Status.INTERVIEW_SCHEDULED, by=by, note=note, interview_at=interview_at
        )

    def approve(self, by=None, note='', stream=None):
        return self.transition_to(self.Status.APPROVED, by=by, note=note, stream=stream)

    def reject(self, by=None, note=''):
        return self.transition_to(self.Status.REJECTED, by=by, note=note)

    def waitlist(self, by=None, note=''):
        return self.transition_to(self.Status.WAITLISTED, by=by, note=note)

    def enroll_as_student(self, by=None, note=''):
        """
        Phase 2 handover hook: mark an approved applicant as enrolled and fire
        `applicant_enrolled` so the future Students module can create the record.
        """
        with transaction.atomic():
            Applicant.objects.select_for_update().filter(pk=self.pk).exists()
            self.refresh_from_db(fields=['status', 'enrolled_at'])

            if self.status != self.Status.APPROVED:
                raise ValidationError('Only approved applicants can be enrolled as active students.')
            if self.enrolled_at:
                raise ValidationError('This applicant has already been enrolled.')

            self.enrolled_at = timezone.now()
            self.save(update_fields=['enrolled_at', 'updated_at'])

            ApplicationStatusLog.objects.create(
                applicant=self,
                from_status=self.status,
                to_status=self.status,
                note=note or f'Enrolled as active student ({self.student_id}).',
                changed_by=by,
            )

        applicant_enrolled.send(sender=Applicant, applicant=self, enrolled_by=by)
        return self


class ApplicationStatusLog(models.Model):
    """Audit trail: one row per status change (including the initial submission)."""

    applicant = models.ForeignKey(
        Applicant, on_delete=models.CASCADE, related_name='status_logs'
    )
    from_status = models.CharField(
        max_length=30, choices=Applicant.Status.choices, blank=True
    )
    to_status = models.CharField(max_length=30, choices=Applicant.Status.choices)
    note = models.TextField(blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='application_status_changes',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        start = self.get_from_status_display() or 'New'
        return f'{self.applicant.application_number}: {start} → {self.get_to_status_display()}'
