"""
Tests for Unit 1: core pages, authentication guards, and HTMX utilities.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class CoreUnit1Tests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username='staff',
            email='staff@brightfield.edu',
            password='TestPassword123!',
        )

    def test_home_renders_school_name(self):
        response = self.client.get(reverse('core:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, settings.SCHOOL_NAME)

    def test_dashboard_requires_login(self):
        dashboard_url = reverse('core:dashboard')
        response = self.client.get(dashboard_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('admin:login'), response['Location'])

    def test_dashboard_logged_in(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Recent applications')

    def test_demo_table_htmx_fragment(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse('core:demo_table'),
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<html')
        self.assertContains(response, 'BFA-2026-0012')

    def test_demo_toast_htmx_appends_oob_toast(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('core:demo_toast'),
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'hx-swap-oob="beforeend:#toast-container"')
        self.assertContains(
            response,
            'HTMX, CSRF and toast notifications are wired up correctly.',
        )

    def test_demo_toast_non_htmx_does_not_append_oob_toast(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('core:demo_toast'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'hx-swap-oob')
