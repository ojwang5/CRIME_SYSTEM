"""Central role-based data access helpers.

Every module should pass its querysets through these helpers before showing
location-based data.  That keeps the rule in one place:

* super administrators, national officers and intelligence officers see the
  whole country;
* regional officers see only their region;
* district officers see only their district;
* station registrars see only their station.

The helpers are intentionally queryset based so they work for lists,
dashboards, exports and API feeds alike.
"""
from django.db.models import Q

NATIONAL_SCOPE_ROLES = ('super_admin', 'national_officer', 'intelligence')


def _authenticated(user):
    return bool(getattr(user, 'is_authenticated', False))


def has_national_scope(user):
    """True when the officer is allowed to see the whole country."""
    return _authenticated(user) and getattr(user, 'role', None) in NATIONAL_SCOPE_ROLES


def can_manage_locations(user):
    """Only national administrators may edit the region/district/station tree."""
    return _authenticated(user) and (
        getattr(user, 'is_super_admin', False) or getattr(user, 'is_national', False)
    )


def can_create_cases(user):
    """Roles that may open a new case record."""
    return _authenticated(user) and bool(
        getattr(user, 'can_enter_crime', False)
        or getattr(user, 'is_national', False)
    )


def can_edit_cases(user):
    """Roles that may add or change a case record."""
    if not _authenticated(user):
        return False
    return bool(
        getattr(user, 'can_enter_crime', False)
        or getattr(user, 'is_regional', False)
        or getattr(user, 'is_national', False)
        or getattr(user, 'is_super_admin', False)
    )


def scope_cases(qs, user):
    """Limit a CrimeCase (or related) queryset to the officer's area."""
    if not _authenticated(user):
        return qs.none()
    if has_national_scope(user):
        return qs
    if getattr(user, 'is_regional', False):
        return qs.filter(region_id=user.region_id) if user.region_id else qs.none()
    if getattr(user, 'is_district', False):
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if getattr(user, 'is_station_registrar', False):
        return qs.filter(station_id=user.station_id) if user.station_id else qs.none()
    return qs.none()


def scope_regions(qs, user):
    """Limit a Region queryset to the officer's area."""
    if not _authenticated(user):
        return qs.none()
    if has_national_scope(user):
        return qs
    if getattr(user, 'is_regional', False):
        return qs.filter(pk=user.region_id) if user.region_id else qs.none()
    if getattr(user, 'is_district', False):
        return qs.filter(pk=user.district.region_id) if user.district_id else qs.none()
    if getattr(user, 'is_station_registrar', False):
        return qs.filter(pk=user.station.region_id) if user.station_id else qs.none()
    return qs.none()


def scope_districts(qs, user):
    """Limit a District queryset to the officer's area."""
    if not _authenticated(user):
        return qs.none()
    if has_national_scope(user):
        return qs
    if getattr(user, 'is_regional', False):
        return qs.filter(region_id=user.region_id) if user.region_id else qs.none()
    if getattr(user, 'is_district', False):
        return qs.filter(pk=user.district_id) if user.district_id else qs.none()
    if getattr(user, 'is_station_registrar', False):
        return qs.filter(pk=user.station.district_id) if user.station_id else qs.none()
    return qs.none()


def scope_stations(qs, user):
    """Limit a PoliceStation queryset to the officer's area."""
    if not _authenticated(user):
        return qs.none()
    if has_national_scope(user):
        return qs
    if getattr(user, 'is_regional', False):
        return qs.filter(region_id=user.region_id) if user.region_id else qs.none()
    if getattr(user, 'is_district', False):
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if getattr(user, 'is_station_registrar', False):
        return qs.filter(pk=user.station_id) if user.station_id else qs.none()
    return qs.none()


def scope_alerts(qs, user, case_field='case', hotspot_field='hotspot'):
    """Limit an Alert queryset to cases/hotspots inside the officer's area.

    The intelligence models are imported inside the function to avoid a
    circular import when the intelligence app imports this module.
    """
    from ai_engine.models import Hotspot as HotspotModel

    if has_national_scope(user):
        hotspot_qs = HotspotModel.objects.all()
    elif getattr(user, 'is_regional', False):
        hotspot_qs = (
            HotspotModel.objects.filter(region_id=user.region_id)
            if user.region_id else HotspotModel.objects.none()
        )
    elif getattr(user, 'is_district', False):
        hotspot_qs = (
            HotspotModel.objects.filter(district_id=user.district_id)
            if user.district_id else HotspotModel.objects.none()
        )
    elif getattr(user, 'is_station_registrar', False):
        hotspot_qs = (
            HotspotModel.objects.filter(district_id=user.station.district_id)
            if user.station_id else HotspotModel.objects.none()
        )
    else:
        hotspot_qs = HotspotModel.objects.none()

    from crimes.models import CrimeCase

    cases = scope_cases(CrimeCase.objects.all(), user)
    return qs.filter(
        Q(**{f'{case_field}__in': cases})
        | Q(**{f'{hotspot_field}__in': hotspot_qs})
    )
