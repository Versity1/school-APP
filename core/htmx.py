"""
Reusable HTMX helpers and Class-Based View mixins.
"""


class HtmxTemplateMixin:
    """
    Selects a partial template automatically for non-boosted HTMX requests.

    Intended for list, filter, and detail CBVs in later units (e.g., Unit 4/5):
    - Full page load (or boosted navigation): renders `template_name`.
    - Targeted HTMX fragment request (`request.htmx` and not `request.htmx.boosted`):
      renders `partial_template_name` when defined.
    """

    partial_template_name = None

    def get_template_names(self):
        htmx = getattr(self.request, 'htmx', None)
        if htmx and not htmx.boosted and self.partial_template_name:
            return [self.partial_template_name]
        return super().get_template_names()
