"""Role-aware querysets shared by the intelligence screens."""
from __future__ import annotations

from core.models import District, Region
from crimes.models import CrimeCase


def scoped_cases(user):
    qs = CrimeCase.objects.all()
    if user.is_super_admin or user.is_national or user.is_intelligence:
        return qs
    if user.is_regional:
        return qs.filter(region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return qs.filter(station_id=user.station_id) if user.station_id else qs.none()
    return qs.none()


def scoped_districts(user):
    if user.is_super_admin or user.is_national or user.is_intelligence:
        return District.objects.all()
    if user.is_regional:
        return District.objects.filter(region_id=user.region_id) if user.region_id else District.objects.none()
    if user.is_district:
        return District.objects.filter(pk=user.district_id) if user.district_id else District.objects.none()
    if user.is_station_registrar:
        return (
            District.objects.filter(pk=user.station.district_id)
            if user.station_id else District.objects.none()
        )
    return District.objects.none()


def scoped_regions(user):
    if user.is_super_admin or user.is_national or user.is_intelligence:
        return Region.objects.all()
    if user.is_regional and user.region_id:
        return Region.objects.filter(pk=user.region_id)
    if user.is_district and user.district_id:
        return Region.objects.filter(pk=user.district.region_id)
    if user.is_station_registrar and user.station_id:
        return Region.objects.filter(pk=user.station.region_id)
    return Region.objects.none()


def can_view_intelligence(user) -> bool:
    return user.is_authenticated and user.role in (
        'super_admin', 'national_officer', 'regional_officer',
        'district_officer', 'station_registrar', 'intelligence',
    )


def scoped_hotspots(user):
    """Hotspot queryset limited to the officer's area of responsibility."""
    from ai_engine.models import Hotspot

    qs = Hotspot.objects.select_related('region', 'district', 'predicted_category')
    if user.is_regional:
        return qs.filter(region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return (
            qs.filter(district_id=user.station.district_id)
            if user.station_id else qs.none()
        )
    return qs


def scoped_patrol_plans(user):
    """Patrol plan queryset limited to the officer's area of responsibility."""
    from ai_engine.models import PatrolPlan

    qs = PatrolPlan.objects.select_related('district', 'district__region', 'expected_category')
    if user.is_regional:
        return qs.filter(district__region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return (
            qs.filter(district_id=user.station.district_id)
            if user.station_id else qs.none()
        )
    return qs


def scoped_offenders(user):
    """Offender queryset limited to the officer's area of responsibility."""
    from ai_engine.models import Offender

    qs = Offender.objects.select_related('district')
    if user.is_regional:
        return qs.filter(district__region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return (
            qs.filter(district_id=user.station.district_id)
            if user.station_id else qs.none()
        )
    return qs


def scoped_alerts(user):
    """Alerts linked to cases or hotspots inside the officer's area."""
    from django.db.models import Q

    from ai_engine.models import Alert

    return Alert.objects.filter(
        Q(case__in=scoped_cases(user)) | Q(hotspot__in=scoped_hotspots(user))
    ).select_related('case', 'case__category', 'case__district', 'case__region', 'hotspot')
