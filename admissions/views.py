"""
Views for the Admissions module (Units 3–6):
- Multi-step HTMX admission wizard (public & front-desk)
- Public application status tracker
- Staff Admissions Dashboard with live HTMX search/filter/pagination & OOB KPIs
- Applicant Detail Offcanvas drawer with real-time status transitions & OOB updates
- Printable Admission Offer Letter & Phase 2 enrollment handover hook
"""
import datetime
import os
import shutil
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views import View
from django.views.generic import DetailView, TemplateView

from .forms import (
    Step1StudentForm,
    Step2GuardianForm,
    Step3AcademicDocsForm,
    TrackApplicationForm,
)
from .models import (
    AcademicSession,
    Applicant,
    ClassStream,
    GradeLevel,
    InvalidStatusTransition,
)

WIZARD_SESSION_KEY = 'admission_wizard_v1'
WIZARD_STEPS = [
    (1, 'Student Info', 'bi-person-vcard'),
    (2, 'Guardian Info', 'bi-people'),
    (3, 'Academic & Docs', 'bi-file-earmark-arrow-up'),
    (4, 'Review & Submit', 'bi-check2-circle'),
]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def get_open_session():
    """Return the active session accepting admissions (preferring current)."""
    return (
        AcademicSession.objects.filter(admissions_open=True)
        .order_by('-is_current', '-start_date')
        .first()
    )


def get_admissions_kpis():
    """Aggregate KPI counts across all applicants for the dashboard header."""
    counts = Applicant.objects.aggregate(
        total=Count('id'),
        pending=Count('id', filter=Q(status=Applicant.Status.PENDING)),
        under_review=Count('id', filter=Q(status=Applicant.Status.UNDER_REVIEW)),
        interview=Count('id', filter=Q(status=Applicant.Status.INTERVIEW_SCHEDULED)),
        approved=Count('id', filter=Q(status=Applicant.Status.APPROVED)),
        rejected=Count('id', filter=Q(status=Applicant.Status.REJECTED)),
        waitlisted=Count('id', filter=Q(status=Applicant.Status.WAITLISTED)),
        enrolled=Count('id', filter=Q(enrolled_at__isnull=False)),
    )
    counts['pending_review'] = counts['pending'] + counts['under_review']
    return counts


def _get_wizard_state(request):
    state = request.session.get(WIZARD_SESSION_KEY)
    if not isinstance(state, dict):
        state = {
            'draft_id': uuid.uuid4().hex,
            'source': Applicant.Source.ONLINE,
            'step1': {},
            'step2': {},
            'step3': {},
            'files': {},
        }
        request.session[WIZARD_SESSION_KEY] = state
    return state


def _save_wizard_state(request, state):
    request.session[WIZARD_SESSION_KEY] = state
    request.session.modified = True


def _store_temp_upload(draft_id, field_name, uploaded_file):
    """Persist an uploaded file temporarily between wizard Step 3 and Step 4."""
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    rel_path = f'admissions/tmp/{draft_id}/{field_name}{ext}'
    if default_storage.exists(rel_path):
        default_storage.delete(rel_path)
    saved_path = default_storage.save(rel_path, uploaded_file)
    return {'path': saved_path, 'name': uploaded_file.name}


def _cleanup_temp_uploads(draft_id):
    if not draft_id:
        return
    tmp_dir = os.path.join(settings.MEDIA_ROOT, 'admissions', 'tmp', draft_id)
    if os.path.isdir(tmp_dir):
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _is_htmx_partial(request):
    htmx = getattr(request, 'htmx', None)
    return bool(htmx and not htmx.boosted)


def _filter_applicants(request):
    """Apply search, status, grade, and source filters from GET parameters."""
    qs = Applicant.objects.select_related('session', 'grade_level', 'assigned_stream')

    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(
            Q(application_number__icontains=q)
            | Q(student_id__icontains=q)
            | Q(first_name__icontains=q)
            | Q(middle_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(guardian_full_name__icontains=q)
            | Q(guardian_email__icontains=q)
            | Q(guardian_phone__icontains=q)
        )

    status = (request.GET.get('status') or '').strip()
    valid_statuses = {choice.value for choice in Applicant.Status}
    if status in valid_statuses:
        qs = qs.filter(status=status)

    grade = (request.GET.get('grade') or '').strip()
    if grade.isdigit():
        qs = qs.filter(grade_level_id=int(grade))

    source = (request.GET.get('source') or '').strip()
    valid_sources = {choice.value for choice in Applicant.Source}
    if source in valid_sources:
        qs = qs.filter(source=source)

    return qs, {'q': q, 'status': status, 'grade': grade, 'source': source}


def _drawer_context(applicant, error_message=None):
    allowed = applicant.allowed_next_statuses()
    streams = ClassStream.objects.filter(
        grade_level=applicant.grade_level, is_active=True
    )
    logs = applicant.status_logs.select_related('changed_by').all()
    return {
        'applicant': applicant,
        'allowed_statuses': allowed,
        'can_mark_review': Applicant.Status.UNDER_REVIEW in allowed,
        'can_schedule_interview': Applicant.Status.INTERVIEW_SCHEDULED in allowed,
        'can_approve': Applicant.Status.APPROVED in allowed,
        'can_waitlist': Applicant.Status.WAITLISTED in allowed,
        'can_reject': Applicant.Status.REJECTED in allowed,
        'streams': streams,
        'status_logs': logs,
        'error_message': error_message,
    }


# ---------------------------------------------------------------------------
# Unit 3: Multi-Step Admission Wizard & Public Tracker
# ---------------------------------------------------------------------------

class ApplyView(View):
    """Public and front-desk 4-step HTMX admission application wizard."""

    def _build_step_context(self, request, step, state, open_session, form=None):
        grade_obj = None
        grade_id = state['step1'].get('grade_level')
        if grade_id:
            grade_obj = GradeLevel.objects.filter(pk=grade_id).first()

        if form is None:
            if step == 1:
                initial = dict(state['step1'])
                form = Step1StudentForm(initial=initial)
            elif step == 2:
                form = Step2GuardianForm(initial=state['step2'])
            elif step == 3:
                form = Step3AcademicDocsForm(initial=state['step3'])

        return {
            'open_session': open_session,
            'step': step,
            'steps': WIZARD_STEPS,
            'form': form,
            'state': state,
            'review_grade': grade_obj,
            'gender_label': dict(Applicant.Gender.choices).get(state['step1'].get('gender', ''), ''),
            'relationship_label': dict(Applicant.Relationship.choices).get(
                state['step2'].get('guardian_relationship', ''), ''
            ),
            'is_front_desk': state.get('source') == Applicant.Source.FRONT_DESK,
        }

    def get(self, request, *args, **kwargs):
        open_session = get_open_session()
        if request.GET.get('reset') == '1':
            old_state = request.session.pop(WIZARD_SESSION_KEY, None)
            if isinstance(old_state, dict):
                _cleanup_temp_uploads(old_state.get('draft_id'))

        state = _get_wizard_state(request)

        # Allow authenticated staff to open the wizard in Front Desk mode.
        requested_source = request.GET.get('source')
        if requested_source == Applicant.Source.FRONT_DESK and request.user.is_authenticated:
            state['source'] = Applicant.Source.FRONT_DESK
            _save_wizard_state(request, state)
        elif requested_source == Applicant.Source.ONLINE:
            state['source'] = Applicant.Source.ONLINE
            _save_wizard_state(request, state)

        try:
            step = int(request.GET.get('step', 1))
        except (TypeError, ValueError):
            step = 1

        # Prevent jumping ahead past completed steps.
        max_allowed = 1
        if state['step1']:
            max_allowed = 2
            if state['step2']:
                max_allowed = 4
        step = max(1, min(step, max_allowed))

        context = self._build_step_context(request, step, state, open_session)
        template = (
            'admissions/partials/wizard_step.html'
            if _is_htmx_partial(request)
            else 'admissions/apply.html'
        )
        return render(request, template, context)

    def post(self, request, *args, **kwargs):
        open_session = get_open_session()
        if not open_session:
            messages.error(request, 'Admissions are currently closed.')
            return render(request, 'admissions/apply.html', {'open_session': None})

        state = _get_wizard_state(request)
        try:
            current_step = int(request.POST.get('current_step', 1))
        except (TypeError, ValueError):
            current_step = 1

        template = (
            'admissions/partials/wizard_step.html'
            if _is_htmx_partial(request)
            else 'admissions/apply.html'
        )

        if current_step == 1:
            form = Step1StudentForm(request.POST)
            if not form.is_valid():
                ctx = self._build_step_context(request, 1, state, open_session, form=form)
                return render(request, template, ctx)

            cleaned = form.cleaned_data
            state['step1'] = {
                'grade_level': cleaned['grade_level'].pk,
                'first_name': cleaned['first_name'],
                'middle_name': cleaned['middle_name'],
                'last_name': cleaned['last_name'],
                'date_of_birth': cleaned['date_of_birth'].isoformat(),
                'gender': cleaned['gender'],
                'nationality': cleaned['nationality'],
                'home_address': cleaned['home_address'],
                'medical_notes': cleaned['medical_notes'],
            }
            _save_wizard_state(request, state)
            ctx = self._build_step_context(request, 2, state, open_session)
            return render(request, template, ctx)

        if current_step == 2:
            form = Step2GuardianForm(request.POST)
            if not form.is_valid():
                ctx = self._build_step_context(request, 2, state, open_session, form=form)
                return render(request, template, ctx)

            state['step2'] = dict(form.cleaned_data)
            _save_wizard_state(request, state)
            ctx = self._build_step_context(request, 3, state, open_session)
            return render(request, template, ctx)

        if current_step == 3:
            form = Step3AcademicDocsForm(request.POST, request.FILES)
            if not form.is_valid():
                ctx = self._build_step_context(request, 3, state, open_session, form=form)
                return render(request, template, ctx)

            state['step3'] = {
                'previous_school_name': form.cleaned_data['previous_school_name'],
                'previous_school_last_class': form.cleaned_data['previous_school_last_class'],
            }
            for doc_field in ('passport_photo', 'birth_certificate', 'transcript'):
                uploaded = form.cleaned_data.get(doc_field)
                if uploaded:
                    state['files'][doc_field] = _store_temp_upload(
                        state['draft_id'], doc_field, uploaded
                    )

            _save_wizard_state(request, state)
            ctx = self._build_step_context(request, 4, state, open_session)
            return render(request, template, ctx)

        # Step 4: Final submission
        if not state.get('step1') or not state.get('step2'):
            messages.warning(request, 'Please complete Student and Guardian details first.')
            ctx = self._build_step_context(request, 1, state, open_session)
            return render(request, template, ctx)

        grade = get_object_or_404(GradeLevel, pk=state['step1']['grade_level'], is_active=True)
        dob = datetime.date.fromisoformat(state['step1']['date_of_birth'])

        with transaction.atomic():
            applicant = Applicant.objects.create(
                session=open_session,
                grade_level=grade,
                source=state.get('source', Applicant.Source.ONLINE),
                first_name=state['step1']['first_name'],
                middle_name=state['step1'].get('middle_name', ''),
                last_name=state['step1']['last_name'],
                date_of_birth=dob,
                gender=state['step1']['gender'],
                nationality=state['step1'].get('nationality', ''),
                home_address=state['step1']['home_address'],
                medical_notes=state['step1'].get('medical_notes', ''),
                guardian_full_name=state['step2']['guardian_full_name'],
                guardian_relationship=state['step2']['guardian_relationship'],
                guardian_phone=state['step2']['guardian_phone'],
                guardian_email=state['step2']['guardian_email'],
                guardian_occupation=state['step2'].get('guardian_occupation', ''),
                guardian_address=state['step2'].get('guardian_address', ''),
                previous_school_name=state.get('step3', {}).get('previous_school_name', ''),
                previous_school_last_class=state.get('step3', {}).get('previous_school_last_class', ''),
            )

            # Attach any uploaded temporary files onto the Applicant record.
            attached_fields = []
            for doc_field in ('passport_photo', 'birth_certificate', 'transcript'):
                file_info = state.get('files', {}).get(doc_field)
                if file_info and default_storage.exists(file_info['path']):
                    with default_storage.open(file_info['path'], 'rb') as fh:
                        getattr(applicant, doc_field).save(
                            file_info['name'], File(fh), save=False
                        )
                    attached_fields.append(doc_field)

            if attached_fields:
                applicant.save(update_fields=attached_fields + ['updated_at'])

        draft_id = state.get('draft_id')
        request.session.pop(WIZARD_SESSION_KEY, None)
        _cleanup_temp_uploads(draft_id)

        messages.success(
            request,
            f'Application {applicant.application_number} submitted successfully!',
        )
        success_template = (
            'admissions/partials/apply_success.html'
            if _is_htmx_partial(request)
            else 'admissions/apply_success_page.html'
        )
        return render(request, success_template, {'applicant': applicant})


class TrackApplicationView(View):
    """Public lookup by Application Reference Number (e.g. BFA-2026-0001)."""

    def _lookup(self, ref):
        if not ref:
            return None
        return (
            Applicant.objects.select_related('session', 'grade_level', 'assigned_stream')
            .prefetch_related('status_logs')
            .filter(application_number__iexact=ref.strip())
            .first()
        )

    def get(self, request, *args, **kwargs):
        ref = (request.GET.get('ref') or '').strip()
        form = TrackApplicationForm(initial={'application_number': ref} if ref else None)
        applicant = self._lookup(ref) if ref else None
        context = {
            'form': form,
            'applicant': applicant,
            'searched': bool(ref),
            'query_ref': ref,
        }
        template = (
            'admissions/partials/track_result.html'
            if _is_htmx_partial(request)
            else 'admissions/track.html'
        )
        return render(request, template, context)

    def post(self, request, *args, **kwargs):
        form = TrackApplicationForm(request.POST)
        applicant = None
        query_ref = ''
        if form.is_valid():
            query_ref = form.cleaned_data['application_number']
            applicant = self._lookup(query_ref)
        context = {
            'form': form,
            'applicant': applicant,
            'searched': True,
            'query_ref': query_ref,
        }
        template = (
            'admissions/partials/track_result.html'
            if _is_htmx_partial(request)
            else 'admissions/track.html'
        )
        return render(request, template, context)


# ---------------------------------------------------------------------------
# Unit 4: Admissions Dashboard & Live Filterable Applicant Table
# ---------------------------------------------------------------------------

class AdmissionsOverviewView(LoginRequiredMixin, TemplateView):
    """Staff admissions dashboard with KPI cards, filter bar, and live table."""

    template_name = 'admissions/overview.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        qs, filters = _filter_applicants(self.request)
        paginator = Paginator(qs, 10)
        page_obj = paginator.get_page(self.request.GET.get('page', 1))

        context.update({
            'kpis': get_admissions_kpis(),
            'grades': GradeLevel.objects.filter(is_active=True),
            'status_choices': Applicant.Status.choices,
            'source_choices': Applicant.Source.choices,
            'page_obj': page_obj,
            'filters': filters,
        })
        return context


class ApplicantTableView(LoginRequiredMixin, TemplateView):
    """HTMX partial returning the filtered, paginated applicant table."""

    template_name = 'admissions/partials/applicant_table.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        qs, filters = _filter_applicants(self.request)
        paginator = Paginator(qs, 10)
        page_obj = paginator.get_page(self.request.GET.get('page', 1))
        context.update({
            'page_obj': page_obj,
            'filters': filters,
        })
        return context


# ---------------------------------------------------------------------------
# Unit 5: Applicant Detail Drawer & Real-Time Status Workflow
# ---------------------------------------------------------------------------

class ApplicantDetailDrawerView(LoginRequiredMixin, DetailView):
    """HTMX partial loaded into the Bootstrap Offcanvas review drawer."""

    model = Applicant
    slug_field = 'public_id'
    slug_url_kwarg = 'public_id'
    template_name = 'admissions/partials/applicant_drawer.html'

    def get_queryset(self):
        return Applicant.objects.select_related('session', 'grade_level', 'assigned_stream')

    def get_context_data(self, **kwargs):
        return _drawer_context(self.object)


class ApplicantTransitionView(LoginRequiredMixin, View):
    """HTMX POST endpoint transitioning an applicant and returning OOB row + KPIs."""

    def post(self, request, public_id, *args, **kwargs):
        applicant = get_object_or_404(
            Applicant.objects.select_related('session', 'grade_level', 'assigned_stream'),
            public_id=public_id,
        )
        target_status = (request.POST.get('target_status') or '').strip()
        note = (request.POST.get('note') or '').strip()
        stream_id = (request.POST.get('stream') or '').strip()
        raw_interview_at = (request.POST.get('interview_at') or '').strip()

        stream = None
        if stream_id.isdigit():
            stream = ClassStream.objects.filter(
                pk=int(stream_id), grade_level=applicant.grade_level
            ).first()

        interview_at = None
        if raw_interview_at:
            parsed = parse_datetime(raw_interview_at)
            if parsed is not None:
                if timezone.is_naive(parsed):
                    parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
                interview_at = parsed

        try:
            applicant.transition_to(
                target_status,
                by=request.user,
                note=note,
                interview_at=interview_at,
                stream=stream,
            )
        except (ValidationError, InvalidStatusTransition, ValueError) as exc:
            msg = '; '.join(exc.messages) if hasattr(exc, 'messages') else str(exc)
            messages.error(request, msg)
            return render(
                request,
                'admissions/partials/applicant_drawer.html',
                _drawer_context(applicant, error_message=msg),
            )

        applicant.refresh_from_db()
        label = applicant.get_status_display()
        extra = f' (Student ID: {applicant.student_id})' if applicant.student_id and applicant.status == Applicant.Status.APPROVED else ''
        messages.success(request, f'{applicant.full_name} marked as {label}{extra}.')

        context = _drawer_context(applicant)
        context['kpis'] = get_admissions_kpis()
        return render(request, 'admissions/partials/drawer_with_oob.html', context)


# ---------------------------------------------------------------------------
# Unit 6: Admission Offer Letter & Enrollment Handover Hook
# ---------------------------------------------------------------------------

class ApplicantEnrollView(LoginRequiredMixin, View):
    """HTMX POST handover hook marking an approved applicant as an active student."""

    def post(self, request, public_id, *args, **kwargs):
        applicant = get_object_or_404(
            Applicant.objects.select_related('session', 'grade_level', 'assigned_stream'),
            public_id=public_id,
        )
        try:
            applicant.enroll_as_student(by=request.user)
        except ValidationError as exc:
            msg = '; '.join(exc.messages) if hasattr(exc, 'messages') else str(exc)
            messages.error(request, msg)
            return render(
                request,
                'admissions/partials/applicant_drawer.html',
                _drawer_context(applicant, error_message=msg),
            )

        messages.success(
            request,
            f'{applicant.full_name} ({applicant.student_id}) enrolled as an active student.',
        )
        context = _drawer_context(applicant)
        context['kpis'] = get_admissions_kpis()
        return render(request, 'admissions/partials/drawer_with_oob.html', context)


class AdmissionLetterView(DetailView):
    """Printable / downloadable Admission Offer Letter for approved applicants."""

    model = Applicant
    slug_field = 'public_id'
    slug_url_kwarg = 'public_id'
    template_name = 'admissions/letter.html'

    def get_queryset(self):
        return Applicant.objects.select_related('session', 'grade_level', 'assigned_stream')

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        if obj.status != Applicant.Status.APPROVED:
            raise Http404('Admission offer letter is only available for approved applicants.')
        return obj
