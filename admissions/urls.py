"""
URL routing for the admissions app.
"""
from django.urls import path

from . import views

app_name = 'admissions'

urlpatterns = [
    path('', views.AdmissionsOverviewView.as_view(), name='overview'),
    path('apply/', views.ApplyView.as_view(), name='apply'),
]
