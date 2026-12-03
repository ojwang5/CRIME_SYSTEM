"""YoolaSMS delivery for manually triggered intelligence alerts."""
from __future__ import annotations

import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ai_engine.models import AlertRecipient, SMSLog

YOOLA_SEND_URL = 'https://yoolasms.com/api/v1/send'
PROVIDER_RESPONSE_FIELDS = {
    'status', 'message_id', 'recipients', 'successful', 'failed',
    'credits_used', 'balance', 'error', 'message',
}


class SMSDeliveryError(Exception):
    def __init__(self, message, provider_response=None):
        super().__init__(message)
        self.provider_response = provider_response or {}


def normalize_phone(phone: str) -> str:
    """Convert Ugandan local numbers to country-code form and validate E.164."""
    raw = (phone or '').strip()
    digits = re.sub(r'\D', '', raw)
    if raw.startswith('+'):
        normalized = digits
    elif raw.startswith('00'):
        normalized = digits[2:]
    elif digits.startswith('0'):
        if len(digits) != 10:
            raise ValueError('Enter a valid Ugandan mobile number.')
        normalized = '256' + digits[1:]
    elif digits.startswith('256') and len(digits) == 12:
        normalized = digits
    elif len(digits) == 9:
        normalized = '256' + digits
    else:
        raise ValueError('Enter a valid Ugandan mobile number.')

    if not 8 <= len(normalized) <= 15:
        raise ValueError('Enter a valid international mobile number.')
    return normalized


def _alert_area(alert):
    if alert.case_id:
        return alert.case.district_id, alert.case.region_id
    if alert.hotspot_id:
        return alert.hotspot.district_id, alert.hotspot.region_id
    return None, None


def recipients_for_alert(alert):
    recipients = AlertRecipient.objects.filter(
        active=True, role=alert.recipient_role,
    ).select_related('user')
    district_id, region_id = _alert_area(alert)
    if alert.recipient_role == 'station_oc':
        station_id = alert.case.station_id if alert.case_id else None
        if not district_id or not station_id:
            return recipients.none()
        return recipients.filter(district_id=district_id, user__station_id=station_id)
    if alert.recipient_role == 'district_commander':
        return recipients.filter(district_id=district_id) if district_id else recipients.none()
    if alert.recipient_role == 'regional_commander':
        return recipients.filter(region_id=region_id) if region_id else recipients.none()
    if alert.recipient_role == 'national_duty':
        return recipients
    return recipients.none()


def _provider_response(payload):
    if not isinstance(payload, dict):
        return {}
    return {
        key: value
        for key, value in payload.items()
        if key in PROVIDER_RESPONSE_FIELDS
        and isinstance(value, (str, int, float, bool, type(None)))
    }


def _post_sms(phone, message, api_key, sender, sandbox):
    payload = {
        'api_key': api_key,
        'phone': phone,
        'message': message,
        'sender': sender,
    }
    if sandbox:
        payload['sandbox'] = True
    request = Request(
        YOOLA_SEND_URL,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urlopen(request, timeout=20) as response:
            raw_response = response.read().decode('utf-8')
            status_code = response.status
    except HTTPError as exc:
        try:
            provider_response = _provider_response(json.loads(exc.read().decode('utf-8')))
        except (UnicodeDecodeError, ValueError):
            provider_response = {}
        detail = provider_response.get('error') or provider_response.get('message')
        raise SMSDeliveryError(
            str(detail or f'YoolaSMS returned HTTP {exc.code}.'),
            provider_response,
        ) from exc
    except (TimeoutError, URLError, OSError) as exc:
        raise SMSDeliveryError('Could not connect to YoolaSMS.') from exc

    try:
        response_data = json.loads(raw_response)
    except (UnicodeDecodeError, ValueError) as exc:
        raise SMSDeliveryError('YoolaSMS returned an invalid response.') from exc
    provider_response = _provider_response(response_data)
    if not 200 <= status_code < 300 or not isinstance(response_data, dict):
        raise SMSDeliveryError('YoolaSMS returned an unsuccessful response.', provider_response)

    try:
        successful = int(response_data.get('successful', 1))
    except (TypeError, ValueError):
        successful = 0
    if response_data.get('status') != 'success' or successful < 1:
        detail = provider_response.get('error') or provider_response.get('message')
        raise SMSDeliveryError(str(detail or 'YoolaSMS did not accept the message.'), provider_response)
    return provider_response


def send_alert_sms(alert):
    """Send an alert once to each matching active recipient and record each outcome."""
    api_key = str(getattr(settings, 'YOOLASMS_API_KEY', '') or '').strip()
    if not api_key:
        raise SMSDeliveryError('Set YOOLASMS_API_KEY before sending alerts.')

    sender = str(getattr(settings, 'YOOLASMS_SENDER', 'YoolaSMS') or 'YoolaSMS').strip()
    sandbox = bool(getattr(settings, 'YOOLASMS_SANDBOX', False))
    recipients = list(recipients_for_alert(alert))
    if not recipients:
        raise SMSDeliveryError('No active SMS recipients match this alert.')

    previously_sent = set(
        SMSLog.objects.filter(
            alert=alert, status__in=('sent', 'delivered'),
        ).values_list('recipient', flat=True)
    )
    seen_numbers = set()
    results = {'sent': 0, 'failed': 0, 'skipped': 0, 'sandbox': sandbox}

    for recipient in recipients:
        try:
            phone = normalize_phone(recipient.phone)
        except ValueError as exc:
            SMSLog.objects.create(
                alert=alert,
                recipient=(recipient.phone or 'invalid')[:20],
                message=alert.message,
                status='failed',
                provider_response={'error': str(exc)},
            )
            results['failed'] += 1
            continue

        if phone in previously_sent or phone in seen_numbers:
            results['skipped'] += 1
            continue
        seen_numbers.add(phone)

        log = SMSLog.objects.create(
            alert=alert, recipient=phone, message=alert.message, status='queued',
        )
        try:
            provider_response = _post_sms(
                phone, alert.message, api_key, sender, sandbox,
            )
        except SMSDeliveryError as exc:
            log.status = 'failed'
            log.provider_response = exc.provider_response or {'error': str(exc)}
            log.save(update_fields=['status', 'provider_response'])
            results['failed'] += 1
            continue

        provider_message_id = provider_response.get('message_id')
        log.provider_message_id = str(provider_message_id or '')[:100]
        log.provider_response = provider_response
        log.status = 'queued' if sandbox else 'sent'
        log.sent_at = None if sandbox else timezone.now()
        log.save(update_fields=[
            'provider_message_id', 'provider_response', 'status', 'sent_at',
        ])
        results['sent'] += 1

    return results


def apply_delivery_callback(payload):
    """Update an SMS log from a verified YoolaSMS final delivery callback."""
    if payload.get('event') != 'sms_delivery':
        return False
    message_id = str(payload.get('message_id') or '').strip()
    phone = payload.get('phone')
    if not message_id or not isinstance(phone, str):
        return False
    try:
        normalized_phone = normalize_phone(phone)
    except ValueError:
        return False

    new_status = {'delivered': 'delivered', 'failed': 'failed', 'rejected': 'failed'}.get(
        str(payload.get('status') or '').lower(),
    )
    if not new_status:
        return False

    with transaction.atomic():
        log = SMSLog.objects.select_for_update().filter(
            provider_message_id=message_id,
            recipient=normalized_phone,
        ).first()
        if not log:
            return False
        if log.status in ('delivered', 'failed'):
            return True

        log.status = new_status
        safe_callback = {
            key: payload.get(key)
            for key in ('event', 'yoola_ref', 'status', 'reason', 'network_code', 'delivered_at')
            if payload.get(key) is None or isinstance(payload.get(key), (str, int, float, bool))
        }
        log.provider_response = {**(log.provider_response or {}), 'delivery': safe_callback}
        log.save(update_fields=['status', 'provider_response'])
    return True
