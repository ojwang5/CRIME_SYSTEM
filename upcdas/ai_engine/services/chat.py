"""Staff chat contact discovery constrained by each user's area of responsibility."""
from django.contrib.auth import get_user_model
from django.db.models import Q


GLOBAL_CHAT_ROLES = ('super_admin', 'national_officer', 'intelligence')


def scoped_chat_users(user):
    """Return active users the requester may start a conversation with."""
    user_model = get_user_model()
    contacts = user_model.objects.filter(is_active=True).exclude(pk=user.pk)

    if user.role in GLOBAL_CHAT_ROLES:
        return contacts.order_by('last_name', 'first_name', 'username')

    visible = Q(role__in=GLOBAL_CHAT_ROLES)
    if user.is_regional and user.region_id:
        visible |= (
            Q(region_id=user.region_id)
            | Q(district__region_id=user.region_id)
            | Q(station__region_id=user.region_id)
        )
    elif user.is_district and user.district_id:
        region_id = user.district.region_id
        visible |= (
            Q(region_id=region_id)
            | Q(district_id=user.district_id)
            | Q(station__district_id=user.district_id)
        )
    elif user.is_station_registrar and user.station_id:
        visible |= (
            Q(region_id=user.station.region_id)
            | Q(district_id=user.station.district_id)
            | Q(station_id=user.station_id)
        )

    return contacts.filter(visible).distinct().order_by(
        'last_name', 'first_name', 'username',
    )
