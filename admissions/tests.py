"""
Tests for Unit 2: Admissions models, validators, status workflow, admin, and seeding.
"""
import datetime
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    AcademicSession,
    Applicant,
    ApplicationStatusLog,
    ClassStream,
    GradeLevel,
    InvalidStatusTransition,
)
from .validators import MaxFileSizeValidator, passport_upload_to


class AdmissionsModelsTests(TestCase):
    def setUp(self):
        self.session = AcademicSession.objects.create(
            name='2026/2027',
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            is_current=True,
            admissions_open=True,
        )
        self.grade7 = GradeLevel.objects.create(name='Grade 7', code='G7', order=7)
        self.grade8 = GradeLevel.objects.create(name='Grade 8', code='G8', order=8)
        self.stream7a = ClassStream.objects.create(grade_level=self.grade7, name='Diamond')
        self.stream8a = ClassStream.objects.create(grade_level=self.grade8, name='Gold')

        User = get_user_model()
        self.staff = User.objects.create_superuser(
            username='officer',
            email='officer@brightfield.edu',
            password='OfficerPassword123!',
        )

    def _make_applicant(self, **overrides):
        defaults = {
            'session': self.session,
            'grade_level': self.grade7,
            'first_name': 'Amara',
            'middle_name': 'Chidinma',
            'last_name': 'Okafor',
            'date_of_birth': datetime.date(2014, 5, 12),
            'gender': Applicant.Gender.FEMALE,
            'nationality': 'Nigerian',
            'home_address': '12 Unity Avenue, Lagos',
            'guardian_full_name': 'Mrs. Ngozi Okafor',
            'guardian_relationship': Applicant.Relationship.MOTHER,
            'guardian_phone': '+234 800 111 2222',
            'guardian_email': 'ngozi.okafor@example.com',
        }
        defaults.update(overrides)
        return Applicant.objects.create(**defaults)

    def test_academic_session_single_current_and_date_validation(self):
        second = AcademicSession.objects.create(
            name='2027/2028',
            start_date=datetime.date(2027, 9, 1),
            end_date=datetime.date(2028, 7, 31),
            is_current=True,
        )
        self.session.refresh_from_db()
        self.assertFalse(self.session.is_current)
        self.assertEqual(AcademicSession.get_current(), second)

        bad = AcademicSession(
            name='2028/2029',
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2028, 9, 1),
        )
        with self.assertRaises(ValidationError):
            bad.full_clean()

    def test_class_stream_unique_per_grade(self):
        with self.assertRaises(IntegrityError):
            ClassStream.objects.create(grade_level=self.grade7, name='Diamond')

    def test_application_number_generation_and_initial_log(self):
        first = self._make_applicant()
        second = self._make_applicant(first_name='Daniel', last_name='Mensah')

        self.assertEqual(first.application_number, 'BFA-2026-0001')
        self.assertEqual(second.application_number, 'BFA-2026-0002')
        self.assertEqual(first.full_name, 'Amara Chidinma Okafor')
        self.assertEqual(first.status_badge, 'pending')

        logs = list(first.status_logs.all())
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].from_status, '')
        self.assertEqual(logs[0].to_status, Applicant.Status.PENDING)

    def test_applicant_clean_validates_dob_and_stream(self):
        future_dob = timezone.localdate() + datetime.timedelta(days=10)
        applicant = self._make_applicant()
        applicant.date_of_birth = future_dob
        with self.assertRaises(ValidationError) as ctx:
            applicant.clean()
        self.assertIn('date_of_birth', ctx.exception.message_dict)

        applicant.date_of_birth = datetime.date(2014, 5, 12)
        applicant.assigned_stream = self.stream8a
        with self.assertRaises(ValidationError) as ctx:
            applicant.clean()
        self.assertIn('assigned_stream', ctx.exception.message_dict)

    def test_valid_status_workflow_and_student_id_generation(self):
        applicant = self._make_applicant()

        applicant.mark_under_review(by=self.staff, note='Documents verified.')
        self.assertEqual(applicant.status, Applicant.Status.UNDER_REVIEW)

        interview_time = timezone.now() + datetime.timedelta(days=5)
        applicant.schedule_interview(interview_time, by=self.staff, note='Panel A')
        self.assertEqual(applicant.status, Applicant.Status.INTERVIEW_SCHEDULED)
        self.assertEqual(applicant.interview_at, interview_time)

        applicant.approve(by=self.staff, note='Excellent assessment.', stream=self.stream7a)
        applicant.refresh_from_db()
        self.assertEqual(applicant.status, Applicant.Status.APPROVED)
        self.assertEqual(applicant.student_id, 'BFA/2026/0001')
        self.assertEqual(applicant.assigned_stream, self.stream7a)
        self.assertIsNotNone(applicant.decision_at)

        # 1 initial submission + 3 transitions = 4 audit log rows
        self.assertEqual(applicant.status_logs.count(), 4)
        latest_log = applicant.status_logs.first()
        self.assertEqual(latest_log.to_status, Applicant.Status.APPROVED)
        self.assertEqual(latest_log.changed_by, self.staff)

    def test_invalid_status_transitions_rejected(self):
        applicant = self._make_applicant()

        # Cannot jump straight from Pending to Approved
        with self.assertRaises(InvalidStatusTransition):
            applicant.approve(by=self.staff)

        # Interview requires interview_at
        applicant.mark_under_review(by=self.staff)
        with self.assertRaises(ValidationError):
            applicant.transition_to(Applicant.Status.INTERVIEW_SCHEDULED, by=self.staff)

        # Rejected can be re-opened to Under Review
        applicant.reject(by=self.staff, note='Incomplete transcript.')
        self.assertEqual(applicant.status, Applicant.Status.REJECTED)
        applicant.mark_under_review(by=self.staff, note='Appeal submitted.')
        self.assertEqual(applicant.status, Applicant.Status.UNDER_REVIEW)

        # Approved is final
        applicant.approve(by=self.staff)
        with self.assertRaises(InvalidStatusTransition):
            applicant.reject(by=self.staff)

    def test_file_validators_and_upload_paths(self):
        validator = MaxFileSizeValidator(1)
        small = SimpleUploadedFile('photo.jpg', b'x' * 100)
        validator(small)  # should not raise

        too_big = SimpleUploadedFile('photo.jpg', b'x' * (1024 * 1024 + 1))
        with self.assertRaises(ValidationError):
            validator(too_big)

        applicant = self._make_applicant()
        path = passport_upload_to(applicant, 'My Photo.PNG')
        self.assertEqual(path, f'admissions/applicants/{applicant.public_id}/passport.png')


class AdmissionsAdminAndSeedTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username='admin_test',
            email='admin@brightfield.edu',
            password='AdminPassword123!',
        )
        self.client.force_login(self.admin_user)

    def test_seed_admissions_command_is_idempotent(self):
        out = StringIO()
        call_command('seed_admissions', '--demo', stdout=out)
        self.assertEqual(AcademicSession.objects.count(), 1)
        self.assertEqual(GradeLevel.objects.count(), 12)
        self.assertEqual(ClassStream.objects.count(), 24)
        self.assertEqual(Applicant.objects.count(), 12)

        # Running a second time should not duplicate records
        call_command('seed_admissions', '--demo', stdout=StringIO())
        self.assertEqual(AcademicSession.objects.count(), 1)
        self.assertEqual(GradeLevel.objects.count(), 12)
        self.assertEqual(ClassStream.objects.count(), 24)
        self.assertEqual(Applicant.objects.count(), 12)

    def test_admin_changelists_render_and_bulk_action_works(self):
        call_command('seed_admissions', '--demo', stdout=StringIO())

        for url_name in (
            'admin:admissions_academicsession_changelist',
            'admin:admissions_gradelevel_changelist',
            'admin:admissions_classstream_changelist',
            'admin:admissions_applicant_changelist',
            'admin:admissions_applicationstatuslog_changelist',
        ):
            response = self.client.get(reverse(url_name))
            self.assertEqual(response.status_code, 200, f'Failed to load {url_name}')

        pending = Applicant.objects.filter(status=Applicant.Status.PENDING).first()
        response = self.client.post(
            reverse('admin:admissions_applicant_changelist'),
            {
                'action': 'action_mark_under_review',
                '_selected_action': [str(pending.pk)],
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Applicant.Status.UNDER_REVIEW)
        self.assertTrue(
            ApplicationStatusLog.objects.filter(
                applicant=pending,
                to_status=Applicant.Status.UNDER_REVIEW,
                changed_by=self.admin_user,
            ).exists()
        )


class AdmissionsWorkflowViewsTests(TestCase):
    """End-to-end tests for Units 3–6 (wizard, tracker, dashboard, drawer, letter, enroll)."""

    def setUp(self):
        self.session = AcademicSession.objects.create(
            name='2026/2027',
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            is_current=True,
            admissions_open=True,
        )
        self.grade7 = GradeLevel.objects.create(name='Grade 7', code='G7', order=7)
        self.stream7 = ClassStream.objects.create(grade_level=self.grade7, name='Diamond')

        User = get_user_model()
        self.staff = User.objects.create_user(
            username='admissions_officer',
            email='officer@brightfield.edu',
            password='OfficerPassword123!',
        )

    def test_multi_step_htmx_wizard_and_tracker(self):
        apply_url = reverse('admissions:apply')

        # Initial GET loads Step 1
        resp = self.client.get(apply_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Step 1: Student Information')

        # Step 1 with missing required fields stays on Step 1 with inline errors
        resp = self.client.post(
            apply_url,
            {'current_step': '1', 'first_name': 'Chidi'},
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Step 1: Student Information')
        self.assertContains(resp, 'is-invalid')

        # Step 1 valid -> advances to Step 2
        resp = self.client.post(
            apply_url,
            {
                'current_step': '1',
                'grade_level': self.grade7.pk,
                'first_name': 'Chidi',
                'middle_name': '',
                'last_name': 'Nwankwo',
                'date_of_birth': '2014-03-15',
                'gender': Applicant.Gender.MALE,
                'nationality': 'Nigerian',
                'home_address': '45 Broad Street, Lagos',
                'medical_notes': '',
            },
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Step 2: Parent / Guardian Information')

        # Step 2 valid -> advances to Step 3
        resp = self.client.post(
            apply_url,
            {
                'current_step': '2',
                'guardian_full_name': 'Mr. Emeka Nwankwo',
                'guardian_relationship': Applicant.Relationship.FATHER,
                'guardian_phone': '+234 800 555 0199',
                'guardian_email': 'emeka@example.com',
                'guardian_occupation': 'Engineer',
                'guardian_address': '',
            },
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Step 3: Academic Background')

        # Step 3 valid -> advances to Step 4 Review
        resp = self.client.post(
            apply_url,
            {
                'current_step': '3',
                'previous_school_name': 'Greenfield Primary',
                'previous_school_last_class': 'Grade 6',
            },
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Step 4: Review')
        self.assertContains(resp, 'Chidi')

        # Step 4 submit -> creates Applicant & returns confirmation + OOB toast
        resp = self.client.post(
            apply_url,
            {'current_step': '4'},
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(resp.status_code, 200)
        applicant = Applicant.objects.get(first_name='Chidi', last_name='Nwankwo')
        self.assertContains(resp, applicant.application_number)
        self.assertContains(resp, 'hx-swap-oob="beforeend:#toast-container"')

        # Public tracker finds the newly submitted application
        track_resp = self.client.post(
            reverse('admissions:track'),
            {'application_number': applicant.application_number},
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(track_resp.status_code, 200)
        self.assertContains(track_resp, 'Chidi Nwankwo')
        self.assertContains(track_resp, 'Application Timeline')

    def test_dashboard_filter_drawer_transition_letter_and_enroll_hook(self):
        from .signals import applicant_enrolled

        applicant = Applicant.objects.create(
            session=self.session,
            grade_level=self.grade7,
            first_name='Zainab',
            last_name='Bello',
            date_of_birth=datetime.date(2014, 7, 20),
            gender=Applicant.Gender.FEMALE,
            home_address='10 Marina Road, Lagos',
            guardian_full_name='Alhaji Bello',
            guardian_relationship=Applicant.Relationship.FATHER,
            guardian_phone='+234 800 222 3333',
            guardian_email='bello@example.com',
        )

        # Offer letter returns 404 before approval
        self.assertEqual(
            self.client.get(reverse('admissions:letter', args=[applicant.public_id])).status_code,
            404,
        )

        self.client.force_login(self.staff)

        # Dashboard & HTMX table filter
        overview_resp = self.client.get(reverse('admissions:overview'))
        self.assertEqual(overview_resp.status_code, 200)
        self.assertContains(overview_resp, 'Zainab Bello')

        table_resp = self.client.get(
            reverse('admissions:applicant_table'),
            {'q': 'Zainab', 'status': 'pending', 'grade': str(self.grade7.pk)},
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(table_resp.status_code, 200)
        self.assertNotContains(table_resp, '<html')
        self.assertContains(table_resp, applicant.application_number)

        # Drawer detail load
        drawer_resp = self.client.get(
            reverse('admissions:applicant_detail', args=[applicant.public_id]),
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(drawer_resp.status_code, 200)
        self.assertContains(drawer_resp, 'Mark Under Review')

        # Transition: Pending -> Under Review (checks OOB row + KPIs + Toast)
        trans_url = reverse('admissions:applicant_transition', args=[applicant.public_id])
        resp = self.client.post(
            trans_url,
            {'target_status': 'under_review', 'note': 'Files look complete.'},
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'id="applicant-row-{applicant.pk}" hx-swap-oob="outerHTML"')
        self.assertContains(resp, 'id="admissions-kpis"')
        self.assertContains(resp, 'hx-swap-oob="beforeend:#toast-container"')

        # Transition: Under Review -> Approved with stream assignment
        resp = self.client.post(
            trans_url,
            {
                'target_status': 'approved',
                'stream': str(self.stream7.pk),
                'note': 'Strong entrance score.',
            },
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(resp.status_code, 200)
        applicant.refresh_from_db()
        self.assertEqual(applicant.status, Applicant.Status.APPROVED)
        self.assertEqual(applicant.assigned_stream, self.stream7)
        self.assertIsNotNone(applicant.student_id)

        # Offer letter now returns 200 with Student ID
        letter_resp = self.client.get(reverse('admissions:letter', args=[applicant.public_id]))
        self.assertEqual(letter_resp.status_code, 200)
        self.assertContains(letter_resp, applicant.student_id)
        self.assertContains(letter_resp, 'Provisional Offer of Admission')

        # Phase 2 enrollment handover hook fires signal and marks applicant enrolled
        signal_calls = []

        def on_enrolled(sender, applicant, enrolled_by, **kwargs):
            signal_calls.append((applicant.pk, enrolled_by))

        applicant_enrolled.connect(on_enrolled)
        try:
            enroll_resp = self.client.post(
                reverse('admissions:applicant_enroll', args=[applicant.public_id]),
                HTTP_HX_REQUEST='true',
            )
            self.assertEqual(enroll_resp.status_code, 200)
            applicant.refresh_from_db()
            self.assertTrue(applicant.is_enrolled)
            self.assertEqual(signal_calls, [(applicant.pk, self.staff)])
            self.assertContains(enroll_resp, 'Handed over to Students')
        finally:
            applicant_enrolled.disconnect(on_enrolled)
