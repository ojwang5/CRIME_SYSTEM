from django.contrib import admin
from .models import Region, District, County, SubCounty, PoliceStation, ActivityLog


@admin.register(Region)
class RegionAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'headquarters']
    search_fields = ['name', 'code']


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ['name', 'region', 'code', 'population']
    list_filter = ['region']
    search_fields = ['name', 'code']


@admin.register(County)
class CountyAdmin(admin.ModelAdmin):
    list_display = ['name', 'district']
    list_filter = ['district__region']
    search_fields = ['name']


@admin.register(SubCounty)
class SubCountyAdmin(admin.ModelAdmin):
    list_display = ['name', 'county']
    search_fields = ['name']


@admin.register(PoliceStation)
class PoliceStationAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'station_type', 'district', 'region', 'officer_in_charge', 'is_active']
    list_filter = ['region', 'district', 'station_type', 'is_active']
    search_fields = ['name', 'code', 'officer_in_charge']


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ['created_at', 'user', 'action', 'module', 'description', 'ip_address']
    list_filter = ['action', 'module', 'created_at']
    search_fields = ['user__username', 'user__first_name', 'user__last_name', 'description', 'object_repr']
    date_hierarchy = 'created_at'
    readonly_fields = ['user', 'action', 'module', 'description', 'object_id', 'object_repr', 'ip_address', 'created_at']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return True
