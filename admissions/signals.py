"""
Django signals for the admissions module.

`applicant_enrolled` is the Phase 2 handover hook: when a staff member clicks
"Enroll as Active Student" on an approved applicant, this signal fires with
`applicant` and `enrolled_by` so a future `students` app can create the
Student profile automatically without tight coupling.
"""
from django.dispatch import Signal

applicant_enrolled = Signal()
