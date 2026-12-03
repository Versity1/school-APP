"""
Core public landing, staff dashboard shell, and Unit 1 HTMX verification views.
"""
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import render
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView


class HomeView(TemplateView):
    """Public landing page introducing the school and online admissions."""

    template_name = 'core/home.html'


class DashboardView(LoginRequiredMixin, TemplateView):
    """Staff dashboard shell demonstrating KPI cards and HTMX loading utilities."""

    template_name = 'core/dashboard.html'


class DemoTableView(LoginRequiredMixin, TemplateView):
    """
    Returns a demo recent-applications table fragment for Unit 1 verification.

    DEMO DATA ONLY: Hardcoded rows will be replaced by real Applicant queries
    in Unit 4.
    """

    template_name = 'core/partials/demo_table.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Artificial delay in DEBUG only so the Bootstrap skeleton loader is visible.
        if settings.DEBUG:
            time.sleep(0.8)

        # Demo rows (to be removed in Unit 4).
        context['rows'] = [
            {
                'name': 'Amara Okafor',
                'ref': 'BFA-2026-0012',
                'grade': 'Grade 7 · Diamond',
                'applied_at': 'Dec 01, 2026',
                'status': 'approved',
                'status_label': 'Approved',
            },
            {
                'name': 'Daniel Mensah',
                'ref': 'BFA-2026-0015',
                'grade': 'Grade 9 · Sapphire',
                'applied_at': 'Dec 01, 2026',
                'status': 'review',
                'status_label': 'Under Review',
            },
            {
                'name': 'Zainab Bello',
                'ref': 'BFA-2026-0018',
                'grade': 'Grade 5 · Gold',
                'applied_at': 'Nov 30, 2026',
                'status': 'interview',
                'status_label': 'Interview',
            },
            {
                'name': 'Chinedu Eze',
                'ref': 'BFA-2026-0021',
                'grade': 'Grade 10 · Emerald',
                'applied_at': 'Nov 29, 2026',
                'status': 'pending',
                'status_label': 'Pending',
            },
            {
                'name': 'Toluwani Adeyemi',
                'ref': 'BFA-2026-0024',
                'grade': 'Grade 8 · Pearl',
                'applied_at': 'Nov 28, 2026',
                'status': 'waitlisted',
                'status_label': 'Waitlisted',
            },
            {
                'name': 'Kofi Boateng',
                'ref': 'BFA-2026-0027',
                'grade': 'Grade 6 · Ruby',
                'applied_at': 'Nov 27, 2026',
                'status': 'rejected',
                'status_label': 'Rejected',
            },
        ]
        return context


class DemoToastView(LoginRequiredMixin, View):
    """
    POST-only demo endpoint to verify HTMX CSRF headers and OOB toast injection.
    """

    def post(self, request, *args, **kwargs):
        # Artificial delay in DEBUG only so the button spinner & disable state are visible.
        if settings.DEBUG:
            time.sleep(0.6)

        messages.success(
            request,
            'HTMX, CSRF and toast notifications are wired up correctly.',
        )
        return render(
            request,
            'core/partials/demo_toast_result.html',
            {'now': timezone.now()},
        )
