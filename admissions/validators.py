"""
Reusable validators and upload-path helpers for admission documents.
"""
import os

from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible

# Allowed extensions per document type.
PHOTO_EXTENSIONS = ['jpg', 'jpeg', 'png']
DOCUMENT_EXTENSIONS = ['pdf', 'jpg', 'jpeg', 'png']

# Size limits (megabytes).
PHOTO_MAX_MB = 2
DOCUMENT_MAX_MB = 5


@deconstructible
class MaxFileSizeValidator:
    """Reject uploaded files larger than `max_mb` megabytes."""

    def __init__(self, max_mb):
        self.max_mb = max_mb

    def __call__(self, file):
        size = getattr(file, 'size', None)
        if size is not None and size > self.max_mb * 1024 * 1024:
            raise ValidationError(
                f'File is too large. Maximum allowed size is {self.max_mb} MB.',
                code='file_too_large',
            )

    def __eq__(self, other):
        return isinstance(other, MaxFileSizeValidator) and self.max_mb == other.max_mb


def _applicant_file_path(instance, filename, kind):
    """
    Store each applicant's files in a private-looking, unguessable folder:
    admissions/applicants/<public_id>/<kind>.<ext>
    """
    ext = os.path.splitext(filename)[1].lower() or ''
    return f'admissions/applicants/{instance.public_id}/{kind}{ext}'


# Module-level functions (not lambdas) so migrations can serialize them.
def passport_upload_to(instance, filename):
    return _applicant_file_path(instance, filename, 'passport')


def birth_certificate_upload_to(instance, filename):
    return _applicant_file_path(instance, filename, 'birth_certificate')


def transcript_upload_to(instance, filename):
    return _applicant_file_path(instance, filename, 'transcript')
