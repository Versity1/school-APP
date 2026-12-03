"""
Custom middleware for HTMX out-of-band UX enhancements.
"""
from django.contrib import messages
from django.template.loader import render_to_string


class HtmxMessagesMiddleware:
    """
    Appends queued Django messages as an HTMX out-of-band toast payload.

    Runs after MessageMiddleware and HtmxMiddleware. On eligible HTML partial
    responses to HTMX requests, consumes pending Django messages and appends
    `partials/toast_oob.html` so Bootstrap Toasts appear without a full reload.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Only attach OOB toasts when handling an HTMX request.
        if not getattr(request, 'htmx', False):
            return response

        # Skip streaming, redirect, HTMX client-redirect, or non-HTML responses.
        if getattr(response, 'streaming', False):
            return response
        if 300 <= response.status_code < 400:
            return response
        if 'HX-Redirect' in response or 'HX-Location' in response:
            return response
        content_type = response.get('Content-Type', '')
        if not content_type.startswith('text/html'):
            return response

        queued = list(messages.get_messages(request))
        if not queued:
            return response

        oob_html = render_to_string(
            'partials/toast_oob.html',
            {'messages': queued},
            request=request,
        )
        charset = response.charset or 'utf-8'
        response.content += oob_html.encode(charset)

        if 'Content-Length' in response:
            response['Content-Length'] = str(len(response.content))

        return response
