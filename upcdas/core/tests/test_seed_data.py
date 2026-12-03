from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from core.management.commands._seed_uganda import (
    _district_picks,
    _feature_centre,
    _load_district_catalogue,
    _pick_dates,
    _station_specs,
    _unique_case_number,
)
from core.management.commands.seed_data import REGIONS


class SeedDataTests(TestCase):
    def test_geojson_centre_uses_longitude_latitude_order(self):
        feature = {
            'geometry': {
                'type': 'Polygon',
                'coordinates': [[[32.5, 0.3], [32.7, 0.5]]],
            },
        }

        self.assertEqual(_feature_centre(feature), (0.4, 32.6))

    def test_catalogue_covers_all_country_districts_with_uganda_coordinates(self):
        catalogue = _load_district_catalogue()

        self.assertEqual(len(catalogue), 146)
        region_names = {name for name, _ in REGIONS}
        for district in catalogue.values():
            self.assertIn(district['region'], region_names)
            self.assertGreaterEqual(district['lat'], -2)
            self.assertLessEqual(district['lat'], 5)
            self.assertGreaterEqual(district['lon'], 29)
            self.assertLessEqual(district['lon'], 36)

    def test_unlisted_districts_get_representative_divisional_stations(self):
        division_types = [
            station_type
            for _, station_type in _station_specs('Example District')
            if station_type == 'divisional'
        ]

        self.assertGreaterEqual(len(division_types), 3)

    def test_case_distribution_includes_every_district(self):
        districts = [SimpleNamespace(name=f'District {index}') for index in range(8)]

        picks = _district_picks(80, districts)

        self.assertEqual({district.name for district in picks}, {
            district.name for district in districts
        })

    def test_date_distribution_includes_both_five_year_range_endpoints(self):
        start = date(2021, 12, 3)
        end = date(2026, 12, 3)

        dates = _pick_dates(300, start, end)

        self.assertIn(start, dates)
        self.assertIn(end, dates)

    def test_case_numbers_skip_existing_demo_numbers(self):
        with patch(
            'core.management.commands._seed_uganda.random.choices',
            side_effect=[list('ABC123'), list('DEF456')],
        ):
            number = _unique_case_number(
                2026, {'DEMO-UPF-2026-ABC123'}, set(),
            )

        self.assertEqual(number, 'DEMO-UPF-2026-DEF456')
