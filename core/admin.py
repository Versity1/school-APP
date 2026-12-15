from django.conf import settings
from django.contrib import admin

# Brand the Django admin with the school name.
admin.site.site_header = f'{settings.SCHOOL_NAME} Admin'
admin.site.site_title = f'{settings.SCHOOL_NAME} Admin'
admin.site.index_title = 'School management'
