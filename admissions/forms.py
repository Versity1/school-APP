"""
Forms for the multi-step admission wizard (Unit 3) and public status tracker.
"""
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.utils import timezone

from .models import Applicant, GradeLevel
from .validators import (
    DOCUMENT_EXTENSIONS,
    DOCUMENT_MAX_MB,
    PHOTO_EXTENSIONS,
    PHOTO_MAX_MB,
    MaxFileSizeValidator,
)


class BootstrapFormMixin:
    """Applies Bootstrap 5 classes and invalid states consistently across all fields."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            widget = field.widget
            css = widget.attrs.get('class', '')
            if isinstance(widget, (forms.Select, forms.SelectMultiple)):
                base = 'form-select'
            elif isinstance(widget, forms.CheckboxInput):
                base = 'form-check-input'
            else:
                base = 'form-control'

            classes = f'{css} {base}'.strip()
            if self.is_bound and name in self.errors:
                classes = f'{classes} is-invalid'
            widget.attrs['class'] = classes


class Step1StudentForm(BootstrapFormMixin, forms.Form):
    grade_level = forms.ModelChoiceField(
        queryset=GradeLevel.objects.filter(is_active=True),
        empty_label='Select target grade level...',
        label='Grade Applying For',
    )
    first_name = forms.CharField(
        max_length=80,
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Amara'}),
    )
    middle_name = forms.CharField(
        max_length=80,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Optional'}),
    )
    last_name = forms.CharField(
        max_length=80,
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Okafor'}),
    )
    date_of_birth = forms.DateField(
        widget=forms.DateInput(attrs={'type': 'date'}),
    )
    gender = forms.ChoiceField(
        choices=[('', 'Select gender...'), *Applicant.Gender.choices],
    )
    nationality = forms.CharField(
        max_length=60,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Nigerian'}),
    )
    home_address = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 2, 'placeholder': 'Street, city, state'}),
    )
    medical_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={'rows': 2, 'placeholder': 'Allergies, medications, or special needs (optional)'}
        ),
    )

    def clean_date_of_birth(self):
        dob = self.cleaned_data['date_of_birth']
        if dob >= timezone.localdate():
            raise ValidationError('Date of birth must be in the past.')
        return dob


class Step2GuardianForm(BootstrapFormMixin, forms.Form):
    guardian_full_name = forms.CharField(
        max_length=160,
        label='Guardian Full Name',
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Mrs. Ngozi Okafor'}),
    )
    guardian_relationship = forms.ChoiceField(
        label='Relationship to Student',
        choices=[('', 'Select relationship...'), *Applicant.Relationship.choices],
    )
    guardian_phone = forms.CharField(
        max_length=30,
        label='Phone Number',
        widget=forms.TextInput(attrs={'placeholder': '+234 800 000 0000'}),
    )
    guardian_email = forms.EmailField(
        label='Email Address',
        widget=forms.EmailInput(attrs={'placeholder': 'parent@example.com'}),
    )
    guardian_occupation = forms.CharField(
        max_length=100,
        required=False,
        label='Occupation',
        widget=forms.TextInput(attrs={'placeholder': 'Optional'}),
    )
    guardian_address = forms.CharField(
        required=False,
        label='Guardian Address',
        widget=forms.Textarea(
            attrs={'rows': 2, 'placeholder': 'Leave blank if same as student address'}
        ),
    )


class Step3AcademicDocsForm(BootstrapFormMixin, forms.Form):
    previous_school_name = forms.CharField(
        max_length=160,
        required=False,
        label='Previous School Name',
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Sunrise Primary School'}),
    )
    previous_school_last_class = forms.CharField(
        max_length=60,
        required=False,
        label='Last Class Completed',
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Grade 6'}),
    )
    passport_photo = forms.ImageField(
        required=False,
        label='Passport Photograph',
        help_text=f'JPG or PNG, max {PHOTO_MAX_MB} MB.',
        validators=[
            FileExtensionValidator(PHOTO_EXTENSIONS),
            MaxFileSizeValidator(PHOTO_MAX_MB),
        ],
    )
    birth_certificate = forms.FileField(
        required=False,
        label='Birth Certificate',
        help_text=f'PDF, JPG, or PNG, max {DOCUMENT_MAX_MB} MB.',
        validators=[
            FileExtensionValidator(DOCUMENT_EXTENSIONS),
            MaxFileSizeValidator(DOCUMENT_MAX_MB),
        ],
    )
    transcript = forms.FileField(
        required=False,
        label='Previous School Transcript / Report Card',
        help_text=f'PDF, JPG, or PNG, max {DOCUMENT_MAX_MB} MB (optional).',
        validators=[
            FileExtensionValidator(DOCUMENT_EXTENSIONS),
            MaxFileSizeValidator(DOCUMENT_MAX_MB),
        ],
    )


class TrackApplicationForm(BootstrapFormMixin, forms.Form):
    application_number = forms.CharField(
        max_length=30,
        label='Application Reference Number',
        widget=forms.TextInput(
            attrs={
                'placeholder': 'e.g. BFA-2026-0001',
                'autocomplete': 'off',
            }
        ),
    )

    def clean_application_number(self):
        return self.cleaned_data['application_number'].strip().upper()
