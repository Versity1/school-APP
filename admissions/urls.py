"""
URL routing for the admissions app (Units 3–6).
"""
from django.urls import path

from . import views

app_name = 'admissions'

urlpatterns = [
    path('', views.AdmissionsOverviewView.as_view(), name='overview'),
    path('table/', views.ApplicantTableView.as_view(), name='applicant_table'),
    path('apply/', views.ApplyView.as_view(), name='apply'),
    path('track/', views.TrackApplicationView.as_view(), name='track'),
    path('<uuid:public_id>/drawer/', views.ApplicantDetailDrawerView.as_view(), name='applicant_detail'),
    path('<uuid:public_id>/transition/', views.ApplicantTransitionView.as_view(), name='applicant_transition'),
    path('<uuid:public_id>/enroll/', views.ApplicantEnrollView.as_view(), name='applicant_enroll'),
    path('<uuid:public_id>/letter/', views.AdmissionLetterView.as_view(), name='letter'),
]
