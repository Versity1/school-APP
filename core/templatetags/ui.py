"""
Template filters for reusable UI partials (skeleton loaders, avatars, etc.).
"""
from django import template

register = template.Library()


@register.filter
def times(value, default=5):
    """Return a range of `value` integers (falling back to `default`)."""
    try:
        count = int(value) if value not in (None, '') else int(default)
    except (TypeError, ValueError):
        count = int(default)
    return range(max(0, count))


@register.filter
def initials(name):
    """Extract up to 2 uppercase initials from a full name or username."""
    if not name:
        return '?'
    parts = str(name).strip().split()
    if not parts:
        return '?'
    if len(parts) == 1:
        return parts[0][:2].upper()
    return f'{parts[0][0]}{parts[-1][0]}'.upper()
