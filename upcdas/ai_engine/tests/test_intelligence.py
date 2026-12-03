import hashlib
import hmac
import json
from datetime import date, time
from urllib.error import URLError
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ai_engine.ml import sms
from ai_engine.ml.features import band_for_hour, mo_family
from ai_engine.ml.repeat_offender import build_profiles
from ai_engine.models import (
    Alert, AlertRecipient, ChatConversation, ChatMessage, Hotspot, SMSLog,
)
from ai_engine.services.chat import scoped_chat_users
from ai_engine.services.scoping import can_view_intelligence, scoped_cases
from ai_engine.services.sms_delivery import normalize_phone
from core.models import District, PoliceStation, Region
from crimes.models import CrimeCase, CrimeCategory

User = get_user_model()


class IntelligenceTestCase(TestCase):
    def setUp(self):
        self.region = Region.objects.create(name='Central', code='CEN')
        self.district = District.objects.create(name='Kampala', code='KLA', region=self.region)
        self.station = PoliceStation.objects.create(
            name='Central Police Station', code='CPS', district=self.district,
            region=self.region, latitude=0.31, longitude=32.58,
        )
        self.category = CrimeCategory.objects.create(
            name='Robbery', code='ROB', severity='high',
        )

    def make_case(self, suspect='', category=None, **kwargs):
        defaults = {
            'station': self.station,
            'district': self.district,
            'region': self.region,
            'category': category or self.category,
            'date_reported': date(2026, 11, 1),
            'date_occurred': date(2026, 11, 1),
            'time_occurred': time(21, 30),
            'weapon_type': 'blade',
            'time_of_day': 'night',
            'suspect_name': suspect,
            'narrative': 'Suspect attacked the victim at a bar and took a phone.',
            'latitude': 0.31,
            'longitude': 32.58,
        }
        defaults.update(kwargs)
        return CrimeCase.objects.create(**defaults)


class FeatureTests(IntelligenceTestCase):
    def test_mo_family_matches_keywords(self):
        self.assertEqual(mo_family('Robbers held the shop at gunpoint'), 'armed')
        self.assertEqual(mo_family('A sim swap using mobile money and social media'), 'cyber')
        self.assertEqual(mo_family('A domestic quarrel between spouses'), 'domestic')

    def test_time_band_boundaries(self):
        self.assertEqual(band_for_hour(23), 'night')
        self.assertEqual(band_for_hour(6), 'morning')
        self.assertEqual(band_for_hour(14), 'afternoon')
        self.assertEqual(band_for_hour(18), 'evening')


class SmsPriorityTests(IntelligenceTestCase):
    def test_high_confidence_serious_case_is_urgent(self):
        case = self.make_case()
        result = sms.prioritise(case, confidence=0.95, hotspot_risk=82, linked_cases=3)
        self.assertEqual(result['priority'], 'urgent')
        self.assertGreaterEqual(result['score'], 78)

    def test_low_confidence_low_severity_is_routine(self):
        category = CrimeCategory.objects.create(name='Trespass', code='TRS', severity='low')
        case = self.make_case(category=category)
        result = sms.prioritise(case, confidence=0.1)
        self.assertEqual(result['priority'], 'routine')
        self.assertLess(result['score'], 58)


class RepeatOffenderProfileTests(IntelligenceTestCase):
    def test_repeat_and_first_time_suspects_are_separated(self):
        self.make_case('Patrick Oryema')
        self.make_case('Patrick Oryema')
        self.make_case('Grace Atim')
        self.make_case('Unknown Male')
        profiles = build_profiles(list(CrimeCase.objects.all()))
        by_name = {profile['name']: profile for profile in profiles}
        self.assertEqual(len(profiles), 2)
        self.assertEqual(by_name['Patrick Oryema']['repeat'], 1)
        self.assertEqual(by_name['Grace Atim']['repeat'], 0)


class ScopingTests(IntelligenceTestCase):
    def test_district_officer_only_sees_their_cases(self):
        self.make_case()
        other_region = Region.objects.create(name='North', code='NOR')
        other_district = District.objects.create(name='Gulu', code='GUL', region=other_region)
        other_station = PoliceStation.objects.create(
            name='Gulu Police Station', code='GULPS', district=other_district,
            region=other_region,
        )
        CrimeCase.objects.create(
            station=other_station, district=other_district, region=other_region,
            category=self.category, date_reported=date(2026, 11, 1),
            date_occurred=date(2026, 11, 1),
        )
        user = User.objects.create_user(
            username='district_officer', password='test',
            role='district_officer', district=self.district, region=self.region,
        )
        self.assertEqual(scoped_cases(user).count(), 1)
        self.assertTrue(can_view_intelligence(user))


class IntelligenceScreenTests(IntelligenceTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username='analyst', password='test', role='national_officer',
        )
        self.client = Client()
        self.client.force_login(self.user)

    def test_overview_renders_without_models(self):
        response = self.client.get(reverse('intelligence:overview'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Crime intelligence overview')

    def test_case_list_renders(self):
        case = self.make_case()
        response = self.client.get(reverse('intelligence:case_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, case.case_number)

    def test_crime_map_renders_with_intelligence_payload(self):
        self.make_case()
        Hotspot.objects.create(
            region=self.region, district=self.district,
            period_start=date(2026, 12, 1), period_end=date(2027, 3, 1),
            center_lat=0.31, center_lon=32.58, radius_km=3,
            risk_score=72, risk_level='high', confidence=0.8,
            predicted_count=12, patrol_window='20:00–23:59',
        )
        response = self.client.get(reverse('crimes:crime_map'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'hotspots')
        self.assertContains(response, 'tile_url_template')
        self.assertContains(response, 'filterStatus')
        self.assertContains(response, 'btnIntel')
        self.assertContains(response, 'assistantPanel')

    def test_map_filters_are_prefilled_from_assistant_deep_links(self):
        response = self.client.get(reverse('crimes:crime_map'), {
            'district': 'Kampala',
            'category': 'Robbery',
            'status': 'open',
            'start': '2026-11-01',
        })
        self.assertEqual(response.status_code, 200)
        filters = json.loads(response.context['initial_filters_json'])
        self.assertEqual(filters['district'], 'Kampala')
        self.assertEqual(filters['category'], 'Robbery')
        self.assertEqual(filters['status'], 'open')
        self.assertEqual(filters['start'], '2026-11-01')

    def test_map_assistant_answers_authenticated_questions(self):
        response = self.client.post(
            reverse('intelligence:assistant'),
            data=json.dumps({'message': 'hello'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['intent'], 'greeting')

    def test_chat_portal_shows_ai_and_staff_channels(self):
        response = self.client.get(reverse('intelligence:chat_portal'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'AI Assistant')
        self.assertContains(response, 'Staff messages')

    def test_direct_chat_sends_messages_and_hides_room_from_nonmembers(self):
        recipient = User.objects.create_user(
            username='chat_peer', password='test', role='station_registrar',
            region=self.region, district=self.district, station=self.station,
        )
        response = self.client.post(
            reverse('intelligence:chat_create'),
            data=json.dumps({'kind': 'direct', 'recipients': [recipient.pk]}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)
        room_id = response.json()['id']

        message_response = self.client.post(
            reverse('intelligence:chat_messages', args=[room_id]),
            data=json.dumps({'message': 'Please review the duty handover.'}),
            content_type='application/json',
        )
        self.assertEqual(message_response.status_code, 201)
        self.assertEqual(ChatMessage.objects.get().body, 'Please review the duty handover.')
        self.assertEqual(ChatConversation.objects.get().participants.count(), 2)

        recipient_client = Client()
        recipient_client.force_login(recipient)
        history = recipient_client.get(reverse('intelligence:chat_messages', args=[room_id]))
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()['messages'][0]['body'], 'Please review the duty handover.')
        self.assertFalse(history.json()['messages'][0]['mine'])

        outsider = User.objects.create_user(
            username='unrelated_officer', password='test', role='station_registrar',
        )
        outsider_client = Client()
        outsider_client.force_login(outsider)
        denied = outsider_client.get(reverse('intelligence:chat_messages', args=[room_id]))
        self.assertEqual(denied.status_code, 404)

    def test_group_chat_creates_memberships_for_all_selected_users(self):
        recipients = [
            User.objects.create_user(
                username=f'group_peer_{index}', password='test',
                role='station_registrar', region=self.region,
                district=self.district, station=self.station,
            )
            for index in range(2)
        ]
        response = self.client.post(
            reverse('intelligence:chat_create'),
            data=json.dumps({
                'kind': 'group',
                'name': 'Kampala duty team',
                'recipients': [user.pk for user in recipients],
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)
        room = ChatConversation.objects.get()
        self.assertEqual(room.name, 'Kampala duty team')
        self.assertEqual(room.participants.count(), 3)

    def test_staff_contacts_respect_area_scope(self):
        scoped_user = User.objects.create_user(
            username='district_chat_user', password='test',
            role='district_officer', region=self.region, district=self.district,
        )
        same_district = User.objects.create_user(
            username='station_chat_user', password='test',
            role='station_registrar', region=self.region,
            district=self.district, station=self.station,
        )
        north = Region.objects.create(name='North', code='NOR')
        outside_scope = User.objects.create_user(
            username='north_chat_user', password='test',
            role='regional_officer', region=north,
        )
        contact_ids = set(scoped_chat_users(scoped_user).values_list('pk', flat=True))
        self.assertIn(same_district.pk, contact_ids)
        self.assertIn(self.user.pk, contact_ids)
        self.assertNotIn(outside_scope.pk, contact_ids)
        self.client.force_login(scoped_user)
        denied = self.client.post(
            reverse('intelligence:chat_create'),
            data=json.dumps({'kind': 'direct', 'recipients': [outside_scope.pk]}),
            content_type='application/json',
        )
        self.assertEqual(denied.status_code, 403)

    def test_anonymous_user_is_sent_to_login(self):
        self.client.logout()
        response = self.client.get(reverse('intelligence:overview'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login', response.url)


class SMSDeliveryTests(IntelligenceTestCase):
    def setUp(self):
        super().setUp()
        self.national_user = User.objects.create_user(
            username='national_sms_operator', password='test', role='national_officer',
        )
        self.client = Client()
        self.client.force_login(self.national_user)
        self.alert = Alert.objects.create(
            case=self.make_case(),
            alert_type='case_risk',
            level='high',
            message='Urgent case alert for testing.',
            recipient_role='district_commander',
        )
        recipient_user = User.objects.create_user(
            username='district_sms_recipient', password='test',
            role='district_officer', district=self.district, region=self.region,
        )
        self.recipient = AlertRecipient.objects.create(
            user=recipient_user, role='district_commander',
            district=self.district, region=self.region, phone='0704 123 456',
        )

    def make_provider_response(self, payload):
        response = MagicMock()
        response.status = 200
        response.read.return_value = json.dumps(payload).encode('utf-8')
        response.__enter__.return_value = response
        return response

    def test_phone_normalization_handles_local_and_international_forms(self):
        self.assertEqual(normalize_phone('0704 123 456'), '256704123456')
        self.assertEqual(normalize_phone('+256704123456'), '256704123456')
        with self.assertRaises(ValueError):
            normalize_phone('1234')

    @override_settings(
        YOOLASMS_API_KEY='test-api-key',
        YOOLASMS_SENDER='UPCDAS',
        YOOLASMS_SANDBOX=False,
    )
    def test_manual_send_logs_success_and_prevents_duplicate_send(self):
        other_region = Region.objects.create(name='North', code='NOR')
        other_district = District.objects.create(name='Gulu', code='GUL', region=other_region)
        other_user = User.objects.create_user(
            username='other_district_sms_recipient', password='test',
            role='district_officer', district=other_district, region=other_region,
        )
        AlertRecipient.objects.create(
            user=other_user, role='district_commander',
            district=other_district, region=other_region, phone='0772 000 111',
        )
        response = self.make_provider_response({
            'status': 'success', 'message_id': 'yoola-123', 'successful': 1,
        })
        with patch('ai_engine.services.sms_delivery.urlopen', return_value=response) as send:
            first = self.client.post(reverse('intelligence:send_alert_sms', args=[self.alert.pk]))
            second = self.client.post(reverse('intelligence:send_alert_sms', args=[self.alert.pk]))

        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(send.call_count, 1)
        log = SMSLog.objects.get(alert=self.alert)
        self.assertEqual(log.recipient, '256704123456')
        self.assertEqual(log.provider_message_id, 'yoola-123')
        self.assertEqual(log.status, 'sent')

    @override_settings(YOOLASMS_API_KEY='', YOOLASMS_SANDBOX=False)
    def test_send_without_credentials_does_not_contact_provider(self):
        with patch('ai_engine.services.sms_delivery.urlopen') as send:
            response = self.client.post(
                reverse('intelligence:send_alert_sms', args=[self.alert.pk]),
                follow=True,
            )
        self.assertContains(response, 'Set YOOLASMS_API_KEY')
        send.assert_not_called()
        self.assertFalse(SMSLog.objects.exists())

    @override_settings(
        YOOLASMS_API_KEY='test-api-key',
        YOOLASMS_SENDER='UPCDAS',
        YOOLASMS_SANDBOX=False,
    )
    def test_provider_failure_is_recorded(self):
        with patch(
            'ai_engine.services.sms_delivery.urlopen',
            side_effect=URLError('network unavailable'),
        ):
            response = self.client.post(
                reverse('intelligence:send_alert_sms', args=[self.alert.pk]),
            )
        self.assertEqual(response.status_code, 302)
        log = SMSLog.objects.get(alert=self.alert)
        self.assertEqual(log.status, 'failed')
        self.assertIn('Could not connect', log.provider_response['error'])

    @override_settings(YOOLASMS_CALLBACK_SECRET='callback-secret')
    def test_signed_delivery_callback_updates_sms_log(self):
        SMSLog.objects.create(
            alert=self.alert,
            recipient='256704123456',
            message=self.alert.message,
            provider_message_id='yoola-123',
            status='sent',
        )
        payload = {
            'event': 'sms_delivery',
            'message_id': 'yoola-123',
            'phone': '0704 123 456',
            'status': 'delivered',
        }
        body = json.dumps(payload).encode('utf-8')
        signature = hmac.new(
            b'callback-secret', body, hashlib.sha256,
        ).hexdigest()
        callback_client = Client(enforce_csrf_checks=True)
        rejected = callback_client.post(
            reverse('intelligence:yoolasms_callback'),
            data=body,
            content_type='application/json',
            HTTP_X_YOOLASMS_SIGNATURE='invalid',
        )
        response = callback_client.post(
            reverse('intelligence:yoolasms_callback'),
            data=body,
            content_type='application/json',
            HTTP_X_YOOLASMS_SIGNATURE=signature,
        )
        self.assertEqual(rejected.status_code, 401)
        self.assertEqual(response.status_code, 200)
        log = SMSLog.objects.get(alert=self.alert)
        self.assertEqual(log.status, 'delivered')
        self.assertEqual(log.provider_response['delivery']['status'], 'delivered')
