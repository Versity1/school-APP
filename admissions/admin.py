"""
Django admin for the admissions module.

Status is read-only on the form: staff change it through the admin actions
(Mark under review / Approve / Waitlist / Reject) so every change goes through
Applicant.transition_to() and is recorded in the audit log.
"""
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.utils.html import format_html

from .models import (
    AcademicSession,
    Applicant,
    ApplicationStatusLog,
    ClassStream,
    GradeLevel,
)

# Badge colours (admin doesn't load the site CSS, so styles are inline).
BADGE_COLOURS = {
    'pending': ('#9A6700', 'rgba(253,185,19,.18)'),
    'review': ('#2B3BFF', 'rgba(43,59,255,.12)'),
    'interview': ('#5925DC', 'rgba(122,90,248,.14)'),
    'approved': ('#027A48', 'rgba(18,183,106,.14)'),
    'rejected': ('#B42318', 'rgba(240,68,56,.14)'),
    'waitlisted': ('#374151', 'rgba(107,114,128,.14)'),
}


def status_pill(applicant):
    fg, bg = BADGE_COLOURS.get(applicant.status_badge, BADGE_COLOURS['pending'])
    return format_html(
        '<span style="display:inline-block;padding:2px 10px;border-radius:999px;'
        'font-weight:600;font-size:11px;color:{};background:{};">{}</span>',
        fg, bg, applicant.get_status_display(),
    )


# ---------------------------------------------------------------------------
# Academic structure
# ---------------------------------------------------------------------------

@admin.register(AcademicSession)
class AcademicSessionAdmin(admin.ModelAdmin):
    list_display = ('name', 'start_date', 'end_date', 'is_current', 'admissions_open', 'applicant_count')
    list_editable = ('admissions_open',)
    search_fields = ('name',)
    actions = ['make_current']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_applicants=Count('applicants'))

    @admin.display(description='Applicants', ordering='_applicants')
    def applicant_count(self, obj):
        return obj._applicants

    @admin.action(description='Set selected session as current')
    def make_current(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(request, 'Select exactly one session.', messages.WARNING)
            return
        session = queryset.first()
        session.is_current = True
        session.save()
        self.message_user(request, f'{session} is now the current session.', messages.SUCCESS)


class ClassStreamInline(admin.TabularInline):
    model = ClassStream
    extra = 0
    fields = ('name', 'capacity', 'is_active')


@admin.register(GradeLevel)
class GradeLevelAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'order', 'is_active', 'stream_count')
    list_editable = ('order', 'is_active')
    search_fields = ('name', 'code')
    inlines = [ClassStreamInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_streams=Count('streams'))

    @admin.display(description='Streams', ordering='_streams')
    def stream_count(self, obj):
        return obj._streams


@admin.register(ClassStream)
class ClassStreamAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'grade_level', 'capacity', 'is_active')
    list_filter = ('grade_level', 'is_active')
    search_fields = ('name', 'grade_level__name')
    list_select_related = ('grade_level',)


# ---------------------------------------------------------------------------
# Applicants
# ---------------------------------------------------------------------------

class ApplicationStatusLogInline(admin.TabularInline):
    """Read-only audit trail shown on the applicant page."""

    model = ApplicationStatusLog
    extra = 0
    can_delete = False
    fields = ('created_at', 'from_status', 'to_status', 'changed_by', 'note')
    readonly_fields = fields
    ordering = ('-created_at', '-id')

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Applicant)
class ApplicantAdmin(admin.ModelAdmin):
    list_display = (
        'application_number', 'full_name', 'grade_level', 'session',
        'status_badge_display', 'source', 'student_id', 'created_at',
    )
    list_filter = ('status', 'session', 'grade_level', 'source', 'gender')
    search_fields = (
        'application_number', 'student_id', 'first_name', 'last_name',
        'guardian_full_name', 'guardian_phone', 'guardian_email',
    )
    list_select_related = ('grade_level', 'session')
    date_hierarchy = 'created_at'
    list_per_page = 25
    autocomplete_fields = ()
    inlines = [ApplicationStatusLogInline]
    actions = ['action_mark_under_review', 'action_approve', 'action_waitlist', 'action_reject']

    readonly_fields = (
        'application_number', 'public_id', 'student_id', 'status_badge_display',
        'decision_at', 'enrolled_at', 'created_at', 'updated_at', 'passport_preview',
    )

    fieldsets = (
        ('Application', {
            'fields': (
                ('application_number', 'status_badge_display'),
                ('session', 'grade_level'),
                ('source', 'assigned_stream'),
                ('student_id', 'public_id'),
            ),
        }),
        ('Student', {
            'fields': (
                ('first_name', 'middle_name', 'last_name'),
                ('date_of_birth', 'gender', 'nationality'),
                'home_address',
                'medical_notes',
            ),
        }),
        ('Guardian', {
            'fields': (
                ('guardian_full_name', 'guardian_relationship'),
                ('guardian_phone', 'guardian_email'),
                'guardian_occupation',
                'guardian_address',
            ),
        }),
        ('Previous school', {
            'fields': (('previous_school_name', 'previous_school_last_class'),),
        }),
        ('Documents', {
            'fields': (('passport_photo', 'passport_preview'), 'birth_certificate', 'transcript'),
        }),
        ('Decision', {
            'fields': (('interview_at', 'decision_at', 'enrolled_at'), ('created_at', 'updated_at')),
        }),
    )

    @admin.display(description='Status', ordering='status')
    def status_badge_display(self, obj):
        if not obj.pk:
            return 'Pending (new)'
        return status_pill(obj)

    @admin.display(description='Photo preview')
    def passport_preview(self, obj):
        if obj.passport_photo:
            return format_html(
                '<img src="{}" style="height:90px;width:90px;object-fit:cover;border-radius:10px;">',
                obj.passport_photo.url,
            )
        return '—'

    # --- Bulk status actions ---
    def _bulk_transition(self, request, queryset, method_name, label):
        done, skipped = 0, []
        for applicant in queryset:
            try:
                getattr(applicant, method_name)(by=request.user, note=f'{label} via admin action.')
                done += 1
            except ValidationError as exc:
                skipped.append(f'{applicant.application_number} ({"; ".join(exc.messages)})')
        if done:
            self.message_user(request, f'{label}: {done} application(s) updated.', messages.SUCCESS)
        if skipped:
            self.message_user(
                request, f'Skipped {len(skipped)}: ' + ', '.join(skipped), messages.WARNING
            )

    @admin.action(description='Mark selected as Under Review')
    def action_mark_under_review(self, request, queryset):
        self._bulk_transition(request, queryset, 'mark_under_review', 'Marked under review')

    @admin.action(description='Approve selected (generates Student ID)')
    def action_approve(self, request, queryset):
        self._bulk_transition(request, queryset, 'approve', 'Approved')

    @admin.action(description='Waitlist selected')
    def action_waitlist(self, request, queryset):
        self._bulk_transition(request, queryset, 'waitlist', 'Waitlisted')

    @admin.action(description='Reject selected')
    def action_reject(self, request, queryset):
        self._bulk_transition(request, queryset, 'reject', 'Rejected')


@admin.register(ApplicationStatusLog)
class ApplicationStatusLogAdmin(admin.ModelAdmin):
    """Read-only audit log browser."""

    list_display = ('applicant', 'from_status', 'to_status', 'changed_by', 'created_at')
    list_filter = ('to_status', 'created_at')
    search_fields = ('applicant__application_number', 'applicant__first_name', 'applicant__last_name', 'note')
    list_select_related = ('applicant', 'changed_by')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
