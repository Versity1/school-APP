"""
Placeholder views for the admissions module (expanded in Units 3-6).
"""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView


class AdmissionsOverviewView(LoginRequiredMixin, TemplateView):
    """Staff admissions overview placeholder (full dashboard arrives in Unit 4)."""

    template_name = 'admissions/overview.html'


class ApplyView(TemplateView):
    """Public online admission application placeholder (wizard arrives in Unit 3)."""

    template_name = 'admissions/apply_placeholder.html'
