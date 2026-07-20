from django.contrib import admin
from .models import Region, District, County, SubCounty, PoliceStation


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
