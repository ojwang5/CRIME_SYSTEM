import json
import urllib.error
from datetime import date, time
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from core.models import District, PoliceStation, Region
from crimes.models import CrimeCase, CrimeCategory

User = get_user_model()


class AssistantTestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.region = Region.objects.create(name='Central', code='CEN')
        self.other_region = Region.objects.create(name='Northern', code='NOR')
        self.district = District.objects.create(
            name='Kampala', code='KLA', region=self.region,
        )
        self.other_district = District.objects.create(
            name='Gulu', code='GUL', region=self.other_region,
        )
        self.station = PoliceStation.objects.create(
            name='Central Police Station', code='CPS', district=self.district,
            region=self.region, latitude=0.31, longitude=32.58,
        )
        self.category = CrimeCategory.objects.create(
            name='Robbery', code='ROB', severity='high',
        )
        self.user = User.objects.create_user(
            username='analyst', password='test', role='national_officer',
        )
        self.client.force_login(self.user)
        self.case = CrimeCase.objects.create(
            station=self.station,
            district=self.district,
            region=self.region,
            category=self.category,
            date_reported=date(2026, 11, 1),
            date_occurred=date(2026, 11, 1),
            time_occurred=time(21, 30),
            time_of_day='night',
            status='open',
            victim_name='Alice Nakato',
            suspect_name='John Okello',
            narrative='Suspect attacked the victim at a bar and took a phone.',
            latitude=0.31,
            longitude=32.58,
        )

    def ask(self, message):
        return self.client.post(
            reverse('intelligence:assistant'),
            data=json.dumps({'message': message}),
            content_type='application/json',
        )


class AssistantEndpointTests(AssistantTestBase):
    def test_get_is_not_allowed(self):
        response = self.client.get(reverse('intelligence:assistant'))
        self.assertEqual(response.status_code, 405)

    def test_help_response_shape(self):
        response = self.ask('Show help')
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn('reply', payload)
        self.assertIn('suggestions', payload)
        self.assertIn('actions', payload)
        self.assertEqual(payload['intent'], 'help')

    def test_case_lookup_uses_case_number(self):
        response = self.ask('Tell me about ' + self.case.case_number)
        payload = response.json()
        self.assertEqual(payload['intent'], 'case-lookup')
        self.assertIn(self.case.case_number, payload['reply'])

    def test_overview_reports_scoped_total(self):
        response = self.ask('How many cases are there?')
        payload = response.json()
        self.assertEqual(payload['intent'], 'overview')
        self.assertIn('1 crime case', payload['reply'])

    def test_blank_question_returns_help(self):
        response = self.ask('')
        self.assertEqual(response.json()['intent'], 'help')

    def test_invalid_json_is_rejected(self):
        response = self.client.post(
            reverse('intelligence:assistant'), data='{not json',
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)

    def test_district_filter_returns_filtered_answer(self):
        response = self.ask('Show robbery cases in Kampala')
        payload = response.json()
        self.assertEqual(payload['intent'], 'filtered-cases')
        self.assertIn('Kampala', payload['reply'])

    def test_trend_reports_recent_months(self):
        response = self.ask('What is the monthly trend?')
        payload = response.json()
        self.assertEqual(payload['intent'], 'trend')
        self.assertIn('Nov 2026', payload['reply'])
        self.assertIn('1 case', payload['reply'])

    def test_filtered_answer_links_to_a_working_map_filter(self):
        response = self.ask('Show robbery cases in Kampala')
        actions = response.json()['actions']
        map_action = next(action for action in actions if 'map' in action['label'].lower())
        query = parse_qs(urlparse(map_action['url']).query)
        map_response = self.client.get(reverse('crimes:crime_map'), query)
        self.assertEqual(map_response.status_code, 200)
        initial = map_response.context['initial_filters_json']
        self.assertIn('Kampala', initial)
        self.assertIn('Robbery', initial)


class AssistantScopeTests(AssistantTestBase):
    def test_regional_officer_only_sees_their_region(self):
        regional = User.objects.create_user(
            username='regional', password='test', role='regional_officer',
            region=self.other_region,
        )
        self.client.force_login(regional)
        payload = self.ask('How many cases are there?').json()
        self.assertIn('no crime cases', payload['reply'].lower())


class MapPageTests(AssistantTestBase):
    def test_map_uses_local_leaflet_assets(self):
        response = self.client.get(reverse('crimes:crime_map'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'static/leaflet/leaflet.js')
        self.assertContains(response, 'static/leaflet/leaflet.css')
        self.assertNotContains(response, 'unpkg.com/leaflet')

    def test_map_reads_initial_filters_from_query_string(self):
        response = self.client.get(
            reverse('crimes:crime_map'),
            {'district': 'Kampala', 'category': 'Robbery', 'status': 'open'},
        )
        self.assertEqual(response.status_code, 200)
        initial = response.context['initial_filters_json']
        self.assertIn('Kampala', initial)
        self.assertIn('Robbery', initial)
        self.assertIn('open', initial)

    def test_map_accepts_primary_keys_in_deep_links(self):
        response = self.client.get(
            reverse('crimes:crime_map'),
            {'district': self.district.pk, 'category': self.category.pk},
        )
        initial = response.context['initial_filters_json']
        self.assertIn('Kampala', initial)
        self.assertIn('Robbery', initial)

    def test_map_includes_the_assistant_widget(self):
        response = self.client.get(reverse('crimes:crime_map'))
        self.assertContains(response, 'id="assistantPanel"')
        self.assertContains(response, reverse('intelligence:assistant'))


class MapTileTests(AssistantTestBase):
    @patch('core.views.urllib.request.urlopen',
           side_effect=urllib.error.URLError('offline'))
    def test_tile_proxy_serves_local_fallback_when_offline(self, mocked):
        response = self.client.get(
            reverse('core:map_tile', args=['positron', 5, 17, 19])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertEqual(response['X-Map-Offline'], '1')

    @patch('core.views.urllib.request.urlopen',
           side_effect=urllib.error.URLError('offline'))
    def test_tile_proxy_stops_retrying_after_failure(self, mocked):
        url = reverse('core:map_tile', args=['positron', 5, 17, 19])
        first = self.client.get(url)
        second = self.client.get(url)
        self.assertEqual(first['X-Map-Offline'], '1')
        self.assertEqual(second['X-Map-Offline'], '1')
        # The negative cache must prevent a second network timeout.
        self.assertEqual(mocked.call_count, 1)

    @patch('core.views.urllib.request.urlopen',
           side_effect=urllib.error.URLError('offline'))
    def test_tile_proxy_retry_bypasses_negative_cache(self, mocked):
        url = reverse('core:map_tile', args=['positron', 5, 17, 19])
        self.client.get(url)
        self.client.get(url + '?retry=1')
        self.assertEqual(mocked.call_count, 2)

    def test_tile_proxy_rejects_unknown_style(self):
        response = self.client.get(
            reverse('core:map_tile', args=['not-a-provider', 5, 17, 19])
        )
        self.assertEqual(response.status_code, 404)

    def test_tile_proxy_requires_authentication(self):
        response = Client().get(
            reverse('core:map_tile', args=['positron', 5, 17, 19])
        )
        self.assertEqual(response.status_code, 302)

    @patch('core.views.urllib.request.urlopen')
    def test_tile_proxy_uses_policy_compliant_user_agent(self, mocked):
        upstream = MagicMock()
        upstream.status = 200
        upstream.headers = {'Content-Type': 'image/png'}
        upstream.read.return_value = b'\x89PNG\r\n\x1a\npayload'
        mocked.return_value.__enter__.return_value = upstream

        response = self.client.get(
            reverse('core:map_tile', args=['positron', 5, 17, 19])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'\x89PNG\r\n\x1a\npayload')
        request = mocked.call_args.args[0]
        self.assertEqual(
            request.headers['User-agent'], settings.MAP_TILE_USER_AGENT
        )
