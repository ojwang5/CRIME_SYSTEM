from django.core.exceptions import ValidationError
from django.test import TestCase
from django.contrib.auth import get_user_model
from datetime import date, datetime, timezone

from core.models import Region, District, PoliceStation
from crimes.models import CrimeCategory, CrimeCase
from ai_engine.models import AISettings, CustodyEvent, Exhibit


class PhaseOneFoundationTests(TestCase):
    def setUp(self):
        self.region = Region.objects.create(name='Central', code='CEN')
        self.district = District.objects.create(name='Kampala', code='KLA', region=self.region)
        self.station = PoliceStation.objects.create(
            name='Central Police Station', code='CPS', district=self.district, region=self.region
        )
        self.category = CrimeCategory.objects.create(name='Theft', code='THEFT')
        self.user = get_user_model().objects.create_user(username='officer', password='test')
        self.case = CrimeCase.objects.create(
            station=self.station,
            district=self.district,
            region=self.region,
            category=self.category,
            date_reported=date(2026, 12, 1),
            date_occurred=date(2026, 12, 1),
            weapon_type='blade',
            time_of_day='evening',
        )

    def test_single_ai_settings_row(self):
        first = AISettings.load()
        first.high_risk_threshold = 72
        first.save()
        AISettings.load()
        self.assertEqual(AISettings.objects.count(), 1)
        self.assertEqual(AISettings.load().high_risk_threshold, 72)

    def test_custody_event_is_append_only(self):
        exhibit = Exhibit.objects.create(exhibit_id='EXH-2026-CPS-000001', case=self.case)
        event = CustodyEvent.objects.create(
            exhibit=exhibit,
            transferred_at=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
            reason='Initial handover',
        )
        event.reason = 'Changed'
        with self.assertRaises(ValidationError):
            event.save()
        with self.assertRaises(ValidationError):
            event.delete()
