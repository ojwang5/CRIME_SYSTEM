from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ['username', 'get_full_name', 'email', 'role', 'region', 'district', 'station', 'is_active']
    list_filter = ['role', 'is_active', 'region', 'district']
    search_fields = ['username', 'first_name', 'last_name', 'email', 'badge_number']
    fieldsets = UserAdmin.fieldsets + (
        ('Police Details', {'fields': ('role', 'phone', 'badge_number', 'rank', 'region', 'district', 'station', 'date_joined_force', 'profile_picture')}),
        ('Intelligence Access', {'fields': ('intelligence_sections',),
                                 'description': 'Comma-separated module keys: overview, assistant, cases, links, patrol, offenders, alerts, chat.'}),
    )
