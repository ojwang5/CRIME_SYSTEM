from django.contrib import admin
from .models import CrimeCategory, Offence, CrimeCase, Evidence


@admin.register(CrimeCategory)
class CrimeCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'severity', 'is_active']
    list_filter = ['severity', 'is_active']
    search_fields = ['name', 'code']


class OffenceInline(admin.TabularInline):
    model = Offence
    extra = 1


@admin.register(Offence)
class OffenceAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'penal_code']
    list_filter = ['category']
    search_fields = ['name', 'penal_code']


class EvidenceInline(admin.TabularInline):
    model = Evidence
    extra = 0


@admin.register(CrimeCase)
class CrimeCaseAdmin(admin.ModelAdmin):
    list_display = ['case_number', 'category', 'district', 'region', 'date_reported', 'status', 'suspect_arrested']
    list_filter = ['status', 'region', 'district', 'category', 'year', 'month', 'suspect_arrested']
    search_fields = ['case_number', 'victim_name', 'suspect_name', 'investigating_officer']
    readonly_fields = ['case_number', 'month', 'year', 'created_at', 'updated_at']
    inlines = [EvidenceInline]
    date_hierarchy = 'date_reported'


@admin.register(Evidence)
class EvidenceAdmin(admin.ModelAdmin):
    list_display = ['title', 'evidence_type', 'case', 'uploaded_at']
    list_filter = ['evidence_type']
    search_fields = ['title', 'case__case_number']
