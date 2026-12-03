"""
URL routing for the core app.
"""
from django.urls import path

from . import views

app_name = 'core'

urlpatterns = [
    path('', views.HomeView.as_view(), name='home'),
    path('dashboard/', views.DashboardView.as_view(), name='dashboard'),
    path('ui/demo-table/', views.DemoTableView.as_view(), name='demo_table'),
    path('ui/demo-toast/', views.DemoToastView.as_view(), name='demo_toast'),
]
