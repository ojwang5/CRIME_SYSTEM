"""Country-wide, multi-year demonstration data for UPCDAS.

The public command is ``seed_data``. This module keeps the generation logic
separate so the data definitions stay readable and the command stays small.
"""
from __future__ import annotations

import hashlib
import json
import random
import string
from datetime import date, time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.db import transaction

from core.models import District, PoliceStation, Region
from crimes.models import CrimeCase, CrimeCategory, Offence

from .seed_data import (
    CASUAL_SUSPECTS,
    CATEGORIES,
    CATEGORY_PROFILES,
    DEFAULT_OFFENCE_WEIGHT,
    DEFAULT_PROFILE,
    DISTRICT_ALIASES,
    DISTRICT_WEIGHTS,
    DISTRICTS_BY_REGION,
    DIVISIONS_BY_DISTRICT,
    GPS_COORDS,
    KIDEPO_DISTRICTS,
    LEGACY_REMAP,
    OFFENCE_WEAPON_OVERRIDES,
    OFFENCE_WEIGHTS,
    OFFENCES_BY_CATEGORY,
    OFFICERS,
    PROPERTY_CATEGORIES,
    PROPERTY_LOST,
    REGIONS,
    SECTION_WEIGHTS,
    SPECIALISTS,
    SUBREGION_TO_REGION,
    SUSPECT_NAMES,
    VICTIM_NAMES,
    VICTIM_OCCUPATIONS,
    VILLAGES,
    time_band_for,
)

User = get_user_model()

DEFAULT_CASES = 4000
DEFAULT_YEARS = 5
BATCH_SIZE = 400

MONTH_FACTORS = [1.10, 0.95, 0.98, 1.02, 1.04, 1.00, 1.02, 1.05, 1.00, 1.06, 1.12, 1.22]

# District-specific temporal patterns so the hotspot model can learn meaningful
# "where + day of week + hour + month" signals from demo data.
DISTRICT_PATTERN_PROFILES = [
    {'days': [4, 5, 6], 'hours': [20, 21, 22, 23, 0], 'months': [11, 12, 1], 'weight': 0.55},
    {'days': [0, 1, 2], 'hours': [6, 7, 8, 18, 19], 'months': [2, 3, 4], 'weight': 0.45},
    {'days': [2, 3, 4], 'hours': [12, 13, 14, 15], 'months': [5, 6, 7], 'weight': 0.40},
    {'days': [5, 6], 'hours': [22, 23, 0, 1, 2], 'months': [8, 9, 10], 'weight': 0.50},
    {'days': [0, 4], 'hours': [9, 10, 11, 16, 17], 'months': [1, 6, 12], 'weight': 0.35},
]


def _district_pattern(district_name: str) -> dict:
    index = int(hashlib.md5(district_name.encode('utf-8')).hexdigest(), 16)
    return DISTRICT_PATTERN_PROFILES[index % len(DISTRICT_PATTERN_PROFILES)]


def _pick_pattern_datetime(district_name: str, category_name: str, start: date, end: date):
    """Pick a date/time with a district pattern, biased by category hour profile."""
    profile = CATEGORY_PROFILES.get(category_name, DEFAULT_PROFILE)
    pattern = _district_pattern(district_name)
    use_pattern = random.random() < pattern['weight']

    # Month selection: blend district seasonality with global month weights.
    months = list(range(1, 13))
    month_weights = []
    for month in months:
        weight = MONTH_FACTORS[month - 1]
        if use_pattern and month in pattern['months']:
            weight *= 2.2
        # slight category seasonality (property crime peaks late year already)
        month_weights.append(weight)
    month = random.choices(months, weights=month_weights, k=1)[0]

    # Pick a date in range matching month and preferred day-of-week.
    candidates = []
    for _ in range(40):
        year = random.randint(start.year, end.year)
        # keep day valid
        day = random.randint(1, 28)
        candidate = date(year, month, day)
        if start <= candidate <= end:
            candidates.append(candidate)
    if not candidates:
        # fallback: any date in range
        delta = (end - start).days
        candidate = start + timedelta(days=random.randint(0, delta))
        candidates = [candidate]

    if use_pattern:
        preferred = [d for d in candidates if d.weekday() in pattern['days']] or candidates
        occurred = random.choice(preferred)
    else:
        occurred = random.choice(candidates)

    # Hour selection: blend category profile and district pattern.
    hour_weights = {}
    for hour in profile.get('hours', [12]):
        hour_weights[hour] = hour_weights.get(hour, 0) + 3.0
    if use_pattern:
        for hour in pattern['hours']:
            hour_weights[hour % 24] = hour_weights.get(hour % 24, 0) + 2.5
    # small noise so model sees variety
    for hour in range(24):
        hour_weights.setdefault(hour, 0.2)
    hours = list(hour_weights.keys())
    weights = [hour_weights[h] for h in hours]
    hour = random.choices(hours, weights=weights, k=1)[0]
    minute = random.choice([0, 10, 15, 20, 30, 40, 45, 50])
    return occurred, time(hour % 24, minute)


def _iter_coordinates(value):
    """Yield ``(lat, lon)`` pairs from any GeoJSON coordinate nesting."""
    if not isinstance(value, (list, tuple)):
        return
    if len(value) >= 2 and all(isinstance(item, (int, float)) for item in value[:2]):
        yield float(value[0]), float(value[1])
        return
    for item in value:
        yield from _iter_coordinates(item)


def _feature_centre(feature):
    points = list(_iter_coordinates((feature.get('geometry') or {}).get('coordinates')))
    if not points:
        return None
    lons = [point[0] for point in points]
    lats = [point[1] for point in points]
    return (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2


def _load_district_catalogue():
    """Return every district in the local boundary file with a police region."""
    explicit_regions = {}
    for region_name, names in DISTRICTS_BY_REGION.items():
        for name in names:
            explicit_regions[DISTRICT_ALIASES.get(name, name)] = region_name

    path = settings.BASE_DIR / 'static' / 'geo' / 'uganda_districts.json'
    entries = {}
    if path.exists():
        with path.open(encoding='utf-8') as handle:
            data = json.load(handle)
        for feature in data.get('features', []):
            properties = feature.get('properties') or {}
            raw_name = (properties.get('district') or '').strip()
            if not raw_name:
                continue
            name = DISTRICT_ALIASES.get(raw_name, raw_name)
            if name in entries:
                continue
            centre = _feature_centre(feature) or GPS_COORDS.get(name, (1.0, 32.0))
            region_name = explicit_regions.get(name)
            if region_name is None and name in KIDEPO_DISTRICTS:
                region_name = 'Kidepo'
            if region_name is None:
                region_name = SUBREGION_TO_REGION.get(
                    (properties.get('subregion') or '').strip(), 'Central'
                )
            entries[name] = {
                'name': name,
                'region': region_name,
                'lat': float(centre[0]),
                'lon': float(centre[1]),
            }

    # Keep the original seed districts even if the boundary file is missing.
    for name, region_name in explicit_regions.items():
        if name not in entries:
            lat, lon = GPS_COORDS.get(name, (1.0, 32.0))
            entries[name] = {
                'name': name, 'region': region_name,
                'lat': float(lat), 'lon': float(lon),
            }
    return entries


def _station_code(district_name, index):
    digest = hashlib.md5(f'{district_name}|{index}'.encode('utf-8')).hexdigest()[:6]
    return f'PS-{digest.upper()}'


def _station_specs(district_name):
    divisions = DIVISIONS_BY_DISTRICT.get(district_name)
    if divisions:
        specs = [(f'{district_name} District Headquarters', 'district_hq')]
        specs.extend(
            (f'{district_name} {division} Division', 'divisional')
            for division in divisions
        )
        if len(divisions) >= 4:
            specs.append((f'{district_name} Central Police Post', 'police_post'))
        return specs
    return [
        (f'{district_name} District Headquarters', 'district_hq'),
        (f'{district_name} Central Division', 'divisional'),
        (f'{district_name} North Division', 'divisional'),
        (f'{district_name} South Division', 'divisional'),
        (f'{district_name} Police Post', 'police_post'),
    ]


def _status_weights(age_days):
    if age_days > 730:
        return [8, 12, 14, 14, 48, 4]
    if age_days > 365:
        return [14, 20, 16, 15, 32, 3]
    if age_days > 90:
        return [30, 28, 18, 12, 10, 2]
    return [46, 30, 14, 7, 2, 1]


def _district_picks(count, districts):
    if count < len(districts):
        return random.sample(districts, count)

    min_per_district = max(1, count // (len(districts) * 4))
    if min_per_district * len(districts) > count:
        min_per_district = 1
    picks = [district for district in districts for _ in range(min_per_district)]
    remaining = count - len(picks)
    if remaining > 0:
        weights = [
            DISTRICT_WEIGHTS.get(
                district.name, 3.0 if 'City' in district.name else 1.0
            )
            for district in districts
        ]
        picks.extend(random.choices(districts, weights=weights, k=remaining))
    random.shuffle(picks)
    return picks


def _unique_case_number(year, existing_numbers, suffixes):
    while True:
        suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
        number = f'DEMO-UPF-{year}-{suffix}'
        if suffix not in suffixes and number not in existing_numbers:
            suffixes.add(suffix)
            existing_numbers.add(number)
            return number


def _parse_end_date(value):
    if isinstance(value, date):
        return value
    if not value:
        return date.today()
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise CommandError('--end-date must use the YYYY-MM-DD format.') from exc


def _clear_existing(command):
    command.stdout.write('Flushing existing crime data...')
    CrimeCase.objects.all().delete()
    Offence.objects.all().delete()
    PoliceStation.objects.all().delete()
    District.objects.all().delete()
    Region.objects.all().delete()
    CrimeCategory.objects.all().delete()


def _remap_legacy_catalogue(cat_map, offence_map, command):
    """Move cases from the old ad-hoc catalogue into APP 111 before deleting it."""
    new_ids = [category.pk for category in cat_map.values()]
    legacy = list(CrimeCategory.objects.exclude(pk__in=new_ids))
    if not legacy:
        return

    fallback_section = cat_map['Other Crimes in General']
    fallback_offence = next(
        offence for offence in offence_map['Other Crimes in General']
        if offence.name == 'Other Penal Code Offences (not categorised)'
    )
    total = 0
    for old in legacy:
        section_name, offence_name = LEGACY_REMAP.get(
            old.name,
            ('Other Crimes in General', 'Other Penal Code Offences (not categorised)'),
        )
        section = cat_map.get(section_name, fallback_section)
        offence = next(
            (item for item in offence_map.get(section_name, []) if item.name == offence_name),
            fallback_offence,
        )
        total += CrimeCase.objects.filter(category=old).update(
            category=section, offence=offence,
        )
        old.delete()

    command.stdout.write(
        command.style.SUCCESS(
            f'  OK: remapped {total} legacy cases into the APP 111 catalogue'
        )
    )


def run(command, options):
    seed = options.get('seed')
    if seed is not None:
        random.seed(seed)

    count = int(options.get('cases') or DEFAULT_CASES)
    years = int(options.get('years') or DEFAULT_YEARS)
    if count <= 0:
        raise CommandError('--cases must be greater than zero.')
    if years <= 0:
        raise CommandError('--years must be greater than zero.')

    end = _parse_end_date(options.get('end_date'))
    try:
        start = end.replace(year=end.year - years)
    except ValueError:
        start = end.replace(year=end.year - years, day=28)
    if start > end:
        raise CommandError('The selected date range is empty.')
    catalogue = _load_district_catalogue()
    if not catalogue:
        raise CommandError('No districts were found in the Uganda boundary catalogue.')
    if count < len(catalogue):
        raise CommandError(
            f'--cases must be at least {len(catalogue)} to include every district.'
        )

    command.stdout.write(command.style.MIGRATE_HEADING('=== CDCAS Data Seeder ==='))
    if options.get('flush'):
        _clear_existing(command)

    # 1. Regions
    command.stdout.write('Creating regions...')
    region_map = {}
    for name, code in REGIONS:
        obj, created = Region.objects.get_or_create(
            code=code, defaults={'name': name, 'headquarters': f'{name} HQ'},
        )
        if not created and obj.name != name:
            obj.name = name
            obj.save(update_fields=['name'])
        region_map[name] = obj
    command.stdout.write(command.style.SUCCESS(f'  OK: {len(region_map)} regions'))

    # 2. Districts
    command.stdout.write('Creating districts...')
    district_map = {}
    for entry in catalogue.values():
        region = region_map.get(entry['region'])
        if region is None:
            continue
        obj, _ = District.objects.update_or_create(
            name=entry['name'], region=region,
            defaults={'code': entry['name'][:3].upper()},
        )
        district_map[entry['name']] = obj
    if len(district_map) != len(catalogue):
        raise CommandError(
            'Some districts do not have a mapped police region; refusing to seed '
            'an incomplete country-wide dataset.'
        )
    command.stdout.write(
        command.style.SUCCESS(f'  OK: {len(district_map)} districts across {len(region_map)} regions')
    )

    # 3. Police stations
    command.stdout.write('Creating police stations...')
    station_list = []
    station_map = {}
    for entry in catalogue.values():
        district = district_map.get(entry['name'])
        if district is None:
            continue
        stations = []
        for index, (station_name, station_type) in enumerate(_station_specs(entry['name'])):
            jitter = 0.02 if index == 0 else 0.08
            obj, _ = PoliceStation.objects.update_or_create(
                code=_station_code(entry['name'], index),
                defaults={
                    'name': station_name,
                    'station_type': station_type,
                    'district': district,
                    'region': district.region,
                    'officer_in_charge': random.choice(OFFICERS),
                    'telephone': f'+256 {random.randint(700, 799)} {random.randint(100000, 999999)}',
                    'latitude': entry['lat'] + random.uniform(-jitter, jitter),
                    'longitude': entry['lon'] + random.uniform(-jitter, jitter),
                    'is_active': True,
                },
            )
            stations.append(obj)
            station_list.append(obj)
        station_map[entry['name']] = stations
    command.stdout.write(
        command.style.SUCCESS(f'  OK: {len(station_list)} police stations and divisions')
    )

    # 4. Crime categories and offences
    command.stdout.write('Creating the APP 111 crime-by-crime catalogue...')
    cat_map = {}
    offence_map = {}
    number = 0
    for order, (name, code, severity) in enumerate(CATEGORIES, start=1):
        obj, _ = CrimeCategory.objects.update_or_create(
            name=name,
            defaults={'code': code, 'severity': severity, 'order': order, 'is_active': True},
        )
        cat_map[name] = obj
        offence_map[name] = []
        for offence_name, penal_code in OFFENCES_BY_CATEGORY.get(name, [(name, '')]):
            number += 1
            offence, _ = Offence.objects.update_or_create(
                category=obj, name=offence_name,
                defaults={
                    'penal_code': penal_code,
                    'number': number,
                    'description': f'{offence_name} recorded under {name} (APP 111 Crime by Crime).',
                },
            )
            offence_map[name].append(offence)
    _remap_legacy_catalogue(cat_map, offence_map, command)
    command.stdout.write(
        command.style.SUCCESS(
            f'  OK: {len(cat_map)} crime sections and {sum(len(items) for items in offence_map.values())} specific crimes'
        )
    )

    # 5. Users
    command.stdout.write('Creating users...')
    admin_user, created = User.objects.get_or_create(
        username='admin',
        defaults={
            'email': 'admin@upf.go.ug', 'first_name': 'System',
            'last_name': 'Administrator', 'role': 'super_admin',
            'is_staff': True, 'is_superuser': True,
        },
    )
    if created:
        admin_user.set_password('Admin@2024')
        admin_user.save(update_fields=['password'])
        command.stdout.write(command.style.SUCCESS('  OK: Superuser admin / Admin@2024'))
    else:
        command.stdout.write('  Admin user already exists.')

    demo_district = district_map.get('Kampala') or next(iter(district_map.values()))
    demo_station = station_map.get(demo_district.name, [None])[0]
    demo_region = demo_district.region
    user_defs = [
        ('regional_officer', 'regional', 'Regional Officer', demo_region, None, None),
        ('district_officer', 'district', 'District Officer', demo_region, demo_district, None),
        ('registrar', 'station', 'Station Registrar', demo_region, demo_district, demo_station),
    ]
    for username, role, display, region, district, station in user_defs:
        user, _ = User.objects.get_or_create(username=username)
        user.first_name = user.first_name or display.split()[0]
        user.last_name = user.last_name or display.split()[-1]
        user.role = role
        user.email = user.email or f'{username}@upf.go.ug'
        user.region = region
        user.district = district
        user.station = station
        user.set_password('Demo@2024')
        user.save()
    command.stdout.write(command.style.SUCCESS('  OK: Demo users created (password: Demo@2024)'))

    # 6. Crime cases
    command.stdout.write(f'Creating {count} crime cases from {start} to {end} with date, time, day, month metadata...')
    district_list = list(district_map.values())
    picks = _district_picks(count, district_list)
    existing_numbers = set(CrimeCase.objects.values_list('case_number', flat=True))
    used_suffixes = set()
    cases = []
    sections = list(cat_map.values())
    section_weights = [SECTION_WEIGHTS.get(section.name, 1) for section in sections]

    for district in picks:
        stations = station_map.get(district.name) or [None]
        station = random.choices(stations, weights=[3] + [1] * (len(stations) - 1))[0]
        if station is None:
            continue
        category = random.choices(sections, weights=section_weights)[0]
        section_offences = offence_map[category.name]
        offence = random.choices(
            section_offences,
            weights=[OFFENCE_WEIGHTS.get(item.name, DEFAULT_OFFENCE_WEIGHT) for item in section_offences],
        )[0]
        profile = CATEGORY_PROFILES.get(category.name, DEFAULT_PROFILE)
        base_lat = station.latitude
        base_lon = station.longitude
        if base_lat is None or base_lon is None:
            base_lat, base_lon = GPS_COORDS.get(district.name, (1.0, 32.0))

        occurred_date, incident_time = _pick_pattern_datetime(
            district.name, category.name, start, end,
        )
        report_date = min(end, occurred_date + timedelta(days=random.randint(0, 3)))

        hour = incident_time.hour
        specialist = SPECIALISTS.get(category.name, [])
        if specialist and random.random() < 0.60:
            suspect = random.choice(specialist)
        else:
            roll = random.random()
            if roll < 0.34:
                suspect = random.choice(CASUAL_SUSPECTS)
            elif roll < 0.78:
                suspect = random.choice(SUSPECT_NAMES)
            else:
                suspect = ''

        age_days = (end - report_date).days
        status = random.choices(
            ['open', 'active', 'pending', 'court', 'closed', 'appealed'],
            weights=_status_weights(age_days),
        )[0]
        arrest_chance = 0.72 if suspect and suspect in specialist else 0.40
        if status in ('closed', 'court'):
            arrest_chance += 0.15
        elif status == 'open':
            arrest_chance -= 0.10
        arrested = random.random() < min(0.92, max(0.08, arrest_chance))
        convicted = status in ('closed', 'court') and arrested and random.random() < (0.45 if status == 'closed' else 0.20)
        charged = arrested and status in ('court', 'closed', 'appealed')

        village = random.choice(VILLAGES)
        if random.random() < 0.35:
            village = f'{district.name} Town'
        division = station.name.replace(f'{district.name} ', '').replace(' Police Station', '')
        division = division.replace(' District Headquarters', 'Central').replace(' Division', '').strip()
        mo = random.choice(profile['mo'])
        weapon = OFFENCE_WEAPON_OVERRIDES.get(offence.name, profile['weapon'])
        if category.name not in ('Terrorism', 'Homicides', 'Narcotics/Drugs', 'Economic Crimes') and random.random() < 0.18:
            weapon = random.choice(['none', 'blunt', 'blade', 'other'])

        property_value = None
        if category.name in PROPERTY_CATEGORIES:
            property_value = round(random.choice([50000, 100000, 250000, 500000, 1000000, 2500000, 5000000]) * random.uniform(0.8, 1.2), -3)
        property_lost = random.choice(PROPERTY_LOST) if property_value else ''
        witnesses = f'Statements recorded from {random.randint(1, 4)} witnesses at the scene.' if random.random() < 0.65 else ''
        court_outcome = ''
        if convicted:
            court_outcome = 'Convicted and sentenced'
        elif status == 'court':
            court_outcome = 'Pending hearing'
        elif status == 'closed':
            court_outcome = 'Closed without conviction'
        elif status == 'appealed':
            court_outcome = 'Under appeal'

        if category.name == 'Child-related Offences':
            victim_age = random.randint(1, 17)
        elif category.name == 'Sex-related Offences':
            victim_age = random.choice([random.randint(6, 17), random.randint(18, 45)])
        else:
            victim_age = random.randint(5, 78)

        narrative = (
            f'Incident reported at {village}, {division}, {district.name} district '
            f'({district.region.name} region). The offence was recorded as '
            f'{offence.name} ({category.name}). The complainant stated that {mo}. '
            f'Scene was visited by officers from {station.name} and statements recorded. '
            f'Suspect was {"arrested at the scene" if arrested else "not yet traced"}.'
        )

        cases.append(CrimeCase(
            case_number=_unique_case_number(report_date.year, existing_numbers, used_suffixes),
            station=station,
            district=district,
            region=district.region,
            category=category,
            offence=offence,
            date_reported=report_date,
            date_occurred=occurred_date,
            time_occurred=incident_time,
            time_of_day=time_band_for(hour),
            weapon_type=weapon,
            month=report_date.month,
            year=report_date.year,
            victim_name=random.choice(VICTIM_NAMES),
            victim_gender=random.choice(['male', 'female', 'unknown']),
            victim_age=victim_age,
            victim_occupation=random.choice(VICTIM_OCCUPATIONS),
            suspect_name=suspect,
            suspect_gender=random.choice(['male', 'female', 'unknown']),
            suspect_age=random.randint(16, 55) if suspect else None,
            suspect_description=mo,
            suspect_arrested=arrested,
            village=village,
            parish=f'{division} Parish',
            sub_county=division,
            latitude=base_lat + random.uniform(-0.08, 0.08),
            longitude=base_lon + random.uniform(-0.08, 0.08),
            status=status,
            investigating_officer=random.choice(OFFICERS),
            investigating_officer_rank=random.choice(OFFICERS).split()[0],
            narrative=f'[SYNTHETIC DEMONSTRATION DATA] {narrative}',
            witnesses=witnesses,
            property_lost=property_lost,
            property_value=property_value,
            property_recovered=bool(property_value and random.random() < 0.28),
            charged_in_court=charged,
            court_outcome=court_outcome,
            convicted=convicted,
            created_by=admin_user,
        ))

    with transaction.atomic():
        CrimeCase.objects.bulk_create(cases, batch_size=BATCH_SIZE)

    command.stdout.write(command.style.SUCCESS(f'  OK: {len(cases)} crime cases'))
    command.stdout.write('')
    command.stdout.write(command.style.SUCCESS('=== Seeding Complete! ==='))
    command.stdout.write(f'  Date range       {start} to {end} ({years} years)')
    command.stdout.write(f'  Regions          {len(region_map)}')
    command.stdout.write(f'  Districts        {len(district_map)}')
    command.stdout.write(f'  Stations         {len(station_list)}')
    command.stdout.write(f'  Crime categories {len(cat_map)}')
    command.stdout.write(f'  Cases            {len(cases)}')
    command.stdout.write('')
    command.stdout.write('Login Credentials:')
    command.stdout.write('  Super Admin       : admin / Admin@2024')
    command.stdout.write('  Regional Officer  : regional_officer / Demo@2024')
    command.stdout.write('  District Officer  : district_officer / Demo@2024')
    command.stdout.write('  Station Registrar : registrar / Demo@2024')
    command.stdout.write('')
    command.stdout.write('Next step: train the models with')
    command.stdout.write('  python manage.py train_intelligence')
