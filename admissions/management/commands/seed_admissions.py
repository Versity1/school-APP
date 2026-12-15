"""
Seed the admissions module with a current session, grade levels and streams.

    python manage.py seed_admissions          # structure only
    python manage.py seed_admissions --demo   # + 12 demo applicants in mixed statuses

Safe to run more than once.
"""
import datetime

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from admissions.models import AcademicSession, Applicant, ClassStream, GradeLevel

STREAMS = ['Gold', 'Diamond']

# (first, last, gender, grade number, target status)
DEMO_APPLICANTS = [
    ('Amara', 'Okafor', 'female', 7, 'approved'),
    ('Daniel', 'Mensah', 'male', 9, 'under_review'),
    ('Zainab', 'Bello', 'female', 5, 'interview_scheduled'),
    ('Chinedu', 'Eze', 'male', 10, 'pending'),
    ('Toluwani', 'Adeyemi', 'female', 8, 'waitlisted'),
    ('Kofi', 'Boateng', 'male', 6, 'rejected'),
    ('Ngozi', 'Nwosu', 'female', 1, 'pending'),
    ('Ibrahim', 'Musa', 'male', 3, 'under_review'),
    ('Fatima', 'Abubakar', 'female', 11, 'approved'),
    ('Emeka', 'Obi', 'male', 4, 'pending'),
    ('Ada', 'Uche', 'female', 12, 'interview_scheduled'),
    ('Tunde', 'Bakare', 'male', 2, 'pending'),
]


class Command(BaseCommand):
    help = 'Create the current academic session, Grades 1–12 with streams, and optional demo applicants.'

    def add_arguments(self, parser):
        parser.add_argument('--demo', action='store_true', help='Also create demo applicants.')

    @transaction.atomic
    def handle(self, *args, **options):
        session, created = AcademicSession.objects.get_or_create(
            name='2026/2027',
            defaults={
                'start_date': datetime.date(2026, 9, 1),
                'end_date': datetime.date(2027, 7, 31),
                'is_current': True,
                'admissions_open': True,
            },
        )
        self.stdout.write(f'Session {session}: {"created" if created else "exists"}')

        grades = {}
        for n in range(1, 13):
            grade, _ = GradeLevel.objects.get_or_create(
                code=f'G{n}', defaults={'name': f'Grade {n}', 'order': n}
            )
            grades[n] = grade
            for stream_name in STREAMS:
                ClassStream.objects.get_or_create(grade_level=grade, name=stream_name)
        self.stdout.write(f'Grade levels: {len(grades)} with streams {", ".join(STREAMS)}')

        if options['demo']:
            self._seed_demo(session, grades)

        self.stdout.write(self.style.SUCCESS('Admissions seed complete.'))

    def _seed_demo(self, session, grades):
        if Applicant.objects.exists():
            self.stdout.write('Applicants already exist; skipping demo applicants.')
            return

        staff = get_user_model().objects.filter(is_superuser=True).order_by('pk').first()
        S = Applicant.Status

        for i, (first, last, gender, grade_no, target) in enumerate(DEMO_APPLICANTS):
            applicant = Applicant.objects.create(
                session=session,
                grade_level=grades[grade_no],
                source=Applicant.Source.FRONT_DESK if i % 3 == 0 else Applicant.Source.ONLINE,
                first_name=first,
                last_name=last,
                date_of_birth=datetime.date(2020 - grade_no, (i % 12) + 1, 10 + i),
                gender=gender,
                nationality='Nigerian',
                home_address=f'{10 + i} Demo Street, Lagos',
                guardian_full_name=f'Mr./Mrs. {last}',
                guardian_relationship=Applicant.Relationship.GUARDIAN,
                guardian_phone=f'+234 800 000 {1000 + i}',
                guardian_email=f'{last.lower()}.family@example.com',
                previous_school_name='Sunrise Primary School' if grade_no > 1 else '',
            )

            # Walk each applicant through valid transitions to reach its target status.
            path = {
                'pending': [],
                'under_review': [S.UNDER_REVIEW],
                'interview_scheduled': [S.UNDER_REVIEW, S.INTERVIEW_SCHEDULED],
                'approved': [S.UNDER_REVIEW, S.INTERVIEW_SCHEDULED, S.APPROVED],
                'waitlisted': [S.UNDER_REVIEW, S.WAITLISTED],
                'rejected': [S.UNDER_REVIEW, S.REJECTED],
            }[target]
            for status in path:
                applicant.transition_to(
                    status,
                    by=staff,
                    note='Demo data.',
                    interview_at=timezone.now() + datetime.timedelta(days=3 + i)
                    if status == S.INTERVIEW_SCHEDULED else None,
                )

        self.stdout.write(f'Demo applicants: {len(DEMO_APPLICANTS)} created')
