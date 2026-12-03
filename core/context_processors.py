"""
Context processors exposing school identity and global UI configuration.
"""
from django.conf import settings


def site(request):
    """Inject school branding and contact metadata into all templates."""
    return {
        'SCHOOL_NAME': getattr(settings, 'SCHOOL_NAME', 'Brightfield Academy'),
        'SCHOOL_TAGLINE': getattr(settings, 'SCHOOL_TAGLINE', ''),
        'SCHOOL_CONTACT': getattr(settings, 'SCHOOL_CONTACT', {}),
    }
