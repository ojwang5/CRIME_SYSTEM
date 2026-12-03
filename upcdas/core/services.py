"""Activity logging helpers for UPCDAS.

Provides a single entry point (`log_activity`) used across all apps to record
user actions in the ActivityLog model. Callers should pass the request object
so the current user and IP address can be captured automatically.
"""
from .models import ActivityLog


def _client_ip(request):
    """Best-effort extraction of the client IP address from a request."""
    if request is None:
        return None
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0].strip()
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip or None


def log_activity(request, action, description, module='',
                 object_id=None, object_repr=None, commit=True):
    """Create an ActivityLog entry.

    Args:
        request:      The HttpRequest (used to infer user + IP). May be None.
        action:       One of ActivityLog.ACTION_* constants.
        description:  Human readable message describing the action.
        module:       Optional module label (e.g. 'cases', 'regions', 'reports').
        object_id:    Optional related object primary key.
        object_repr:  Optional short string representation of the related object.
        commit:       Set to False to build the model instance without saving.
    """
    entry = ActivityLog(
        user=request.user if request is not None and request.user.is_authenticated else None,
        action=action,
        description=description or '',
        module=module or '',
        object_id=object_id,
        object_repr=object_repr or '',
        ip_address=_client_ip(request),
    )
    if commit:
        entry.save()
    return entry
