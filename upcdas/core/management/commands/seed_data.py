"""
Management command to seed the UPCDAS database with Uganda Police data:
  - Regions
  - Districts
  - Police Stations
  - Crime Categories
  - Sample Users
  - Sample Crime Cases
"""
import random
from datetime import date, timedelta
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from core.models import Region, District, PoliceStation
from crimes.models import CrimeCategory, Offence, CrimeCase

User = get_user_model()


REGIONS = [
    ('Kampala Metropolitan', 'KMP'),
    ('Central', 'CTR'),
    ('North Kyoga', 'NKY'),
    ('Rwizi', 'RWZ'),
    ('Albertine', 'ALB'),
    ('Aswa East', 'AWE'),
    ('Aswa West', 'AWW'),
    ('Busoga East', 'BSE'),
    ('Busoga North', 'BSN'),
    ('Busoga South', 'BSS'),
    ('Elgon', 'ELG'),
    ('Karamoja', 'KRM'),
    ('Kidepo', 'KDP'),
    ('Greater Masaka', 'GMK'),
    ('Greater Bushenyi', 'GBY'),
]

DISTRICTS_BY_REGION = {
    'Kampala Metropolitan': ['Kampala', 'Wakiso', 'Mukono'],
    'Central': ['Luweero', 'Nakaseke', 'Kayunga', 'Buikwe'],
    'North Kyoga': ['Lira', 'Apac', 'Dokolo', 'Amolatar'],
    'Rwizi': ['Mbarara', 'Isingiro', 'Kiruhura', 'Ntungamo'],
    'Albertine': ['Hoima', 'Masindi', 'Buliisa', 'Kibaale'],
    'Aswa East': ['Gulu', 'Amuru', 'Nwoya', 'Omoro'],
    'Aswa West': ['Arua', 'Zombo', 'Nebbi', 'Pakwach'],
    'Busoga East': ['Jinja', 'Mayuge', 'Buyende'],
    'Busoga North': ['Iganga', 'Luuka', 'Kaliro'],
    'Busoga South': ['Kamuli', 'Bugweri'],
    'Elgon': ['Mbale', 'Sironko', 'Bududa', 'Manafwa'],
    'Karamoja': ['Moroto', 'Nakapiripirit', 'Kotido', 'Amudat'],
    'Kidepo': ['Kitgum', 'Agago', 'Pader', 'Lamwo'],
    'Greater Masaka': ['Masaka', 'Kalangala', 'Rakai', 'Lyantonde'],
    'Greater Bushenyi': ['Bushenyi', 'Mitooma', 'Rubirizi', 'Sheema'],
}

CATEGORIES = [
    ('Homicide', 'HOM', 'critical'),
    ('Murder', 'MUR', 'critical'),
    ('Aggravated Robbery', 'AGRB', 'critical'),
    ('Simple Robbery', 'SRB', 'high'),
    ('Defilement', 'DEF', 'critical'),
    ('Rape', 'RAP', 'critical'),
    ('Domestic Violence', 'DV', 'high'),
    ('Burglary', 'BGL', 'high'),
    ('Theft', 'THF', 'medium'),
    ('Motor Vehicle Theft', 'MVT', 'high'),
    ('Human Trafficking', 'HT', 'critical'),
    ('Corruption', 'COR', 'high'),
    ('Cyber Crime', 'CYB', 'medium'),
    ('Drug Abuse', 'DRG', 'medium'),
    ('Economic Crime', 'ECO', 'high'),
    ('Land Fraud', 'LFR', 'medium'),
    ('Terrorism', 'TER', 'critical'),
    ('Wildlife Crime', 'WLD', 'high'),
    ('Child Abuse', 'CHD', 'critical'),
    ('Missing Persons', 'MSP', 'medium'),
    ('Traffic Offence', 'TRF', 'low'),
    ('Arson', 'ARS', 'high'),
    ('Fraud', 'FRD', 'medium'),
    ('Assault', 'AST', 'medium'),
    ('Kidnapping', 'KDN', 'critical'),
]

VICTIM_NAMES = [
    'John Okello', 'Mary Nakato', 'James Muwanga', 'Sarah Auma', 'David Kiprotich',
    'Grace Namukasa', 'Peter Opiyo', 'Agnes Namutebi', 'Robert Kato', 'Esther Akello',
    'Samuel Wasswa', 'Judith Nakiganda', 'Paul Mugisha', 'Rose Atim', 'Moses Ssali',
    'Jennifer Zawedde', 'Francis Odeke', 'Christine Nalwoga', 'Charles Tumwine', 'Ann Aber',
]

SUSPECT_NAMES = [
    'Unknown Male', 'John Doe', 'Patrick Oryema', 'James Lubega', 'Unknown Female',
    'Michael Otim', 'Joseph Byaruhanga', 'Stephen Onzima', 'Unknown', 'Richard Wamala',
]

OFFICERS = [
    'IP Okello Richard', 'AIP Nakato Susan', 'SGT Mugisha Paul', 'CPL Atim Grace',
    'DIP Ssali Moses', 'SIP Zawedde Joan', 'ASP Tumwine Alex', 'IP Odeke Francis',
]

VILLAGES = ['Kisenyi', 'Bwaise', 'Mulago', 'Katwe', 'Nakawa', 'Ntinda', 'Muyenga',
            'Kabalagala', 'Bugolobi', 'Kololo', 'Rubaga', 'Nansana', 'Entebbe',
            'Masaka Town', 'Gulu Town', 'Lira Town', 'Mbale Town', 'Mbarara Town']

GPS_COORDS = {
    'Kampala': (0.3476, 32.5825),
    'Wakiso': (0.4047, 32.4572),
    'Mukono': (0.3553, 32.7546),
    'Gulu': (2.7746, 32.2990),
    'Lira': (2.2499, 32.8998),
    'Mbarara': (-0.6072, 30.6545),
    'Mbale': (1.0796, 34.1752),
    'Jinja': (0.4244, 33.2042),
}

STATION_SUFFIXES = ['Central', 'Division A', 'Division B', 'North', 'South', 'East', 'West']


class Command(BaseCommand):
    help = 'Seed the UPCDAS database with Uganda Police data'

    def add_arguments(self, parser):
        parser.add_argument('--cases', type=int, default=200, help='Number of sample crime cases')
        parser.add_argument('--flush', action='store_true', help='Flush existing data first')

    def handle(self, *args, **options):
        if options['flush']:
            self.stdout.write('Flushing existing data...')
            CrimeCase.objects.all().delete()
            PoliceStation.objects.all().delete()
            District.objects.all().delete()
            Region.objects.all().delete()
            CrimeCategory.objects.all().delete()

        self.stdout.write(self.style.MIGRATE_HEADING('=== UPCDAS Data Seeder ==='))

        # 1. Regions
        self.stdout.write('Creating regions...')
        region_map = {}
        for name, code in REGIONS:
            obj, _ = Region.objects.get_or_create(code=code, defaults={'name': name, 'headquarters': f'{name} HQ'})
            region_map[name] = obj
        self.stdout.write(self.style.SUCCESS(f'  ✓ {len(region_map)} regions'))

        # 2. Districts
        self.stdout.write('Creating districts...')
        district_map = {}
        for region_name, districts in DISTRICTS_BY_REGION.items():
            region = region_map.get(region_name)
            if not region:
                continue
            for i, d_name in enumerate(districts):
                obj, _ = District.objects.get_or_create(
                    name=d_name, region=region,
                    defaults={'code': d_name[:3].upper()}
                )
                district_map[d_name] = obj
        self.stdout.write(self.style.SUCCESS(f'  ✓ {len(district_map)} districts'))

        # 3. Police Stations
        self.stdout.write('Creating police stations...')
        station_list = []
        station_counter = 1
        for d_name, district in district_map.items():
            base_lat, base_lon = GPS_COORDS.get(d_name, (1.0, 32.0))
            for suffix in random.sample(STATION_SUFFIXES, min(2, len(STATION_SUFFIXES))):
                code = f'PS{station_counter:04d}'
                obj, created = PoliceStation.objects.get_or_create(
                    code=code,
                    defaults={
                        'name': f'{d_name} {suffix} Police Station',
                        'station_type': 'divisional',
                        'district': district,
                        'region': district.region,
                        'officer_in_charge': random.choice(OFFICERS),
                        'telephone': f'+256 {random.randint(700,799)} {random.randint(100000, 999999)}',
                        'latitude': base_lat + random.uniform(-0.05, 0.05),
                        'longitude': base_lon + random.uniform(-0.05, 0.05),
                        'is_active': True,
                    }
                )
                station_list.append(obj)
                station_counter += 1
        self.stdout.write(self.style.SUCCESS(f'  ✓ {len(station_list)} police stations'))

        # 4. Crime Categories
        self.stdout.write('Creating crime categories...')
        cat_map = {}
        for name, code, severity in CATEGORIES:
            obj, _ = CrimeCategory.objects.get_or_create(
                code=code, defaults={'name': name, 'severity': severity}
            )
            cat_map[name] = obj
        self.stdout.write(self.style.SUCCESS(f'  ✓ {len(cat_map)} crime categories'))

        # 5. Admin User
        self.stdout.write('Creating superuser...')
        if not User.objects.filter(username='admin').exists():
            User.objects.create_superuser(
                username='admin', email='admin@upf.go.ug',
                password='Admin@2024', first_name='System', last_name='Administrator',
                role='super_admin'
            )
            self.stdout.write(self.style.SUCCESS('  ✓ Superuser admin / Admin@2024'))
        else:
            self.stdout.write('  · admin user already exists')

        # Demo users for each role
        demo_district = list(district_map.values())[0]
        demo_station = station_list[0] if station_list else None
        demo_region = list(region_map.values())[0]
        user_defs = [
            ('regional_officer', 'regional', 'regional_officer', demo_region, None, None),
            ('district_officer', 'district', 'district_officer', demo_region, demo_district, None),
            ('registrar', 'station', 'station_registrar', demo_region, demo_district, demo_station),
        ]
        for uname, fname, role, region, district, station in user_defs:
            if not User.objects.filter(username=uname).exists():
                User.objects.create_user(
                    username=uname, password='Demo@2024', first_name=fname.title(),
                    last_name='Officer', role=role, email=f'{uname}@upf.go.ug',
                    region=region, district=district, station=station
                )
        self.stdout.write(self.style.SUCCESS('  ✓ Demo users created (password: Demo@2024)'))

        # 6. Crime Cases
        n = options['cases']
        self.stdout.write(f'Creating {n} sample crime cases...')
        cats = list(cat_map.values())
        statuses = ['open', 'active', 'pending', 'court', 'closed']
        genders = ['male', 'female', 'unknown']
        start_date = date(2023, 1, 1)

        admin_user = User.objects.filter(username='admin').first()
        created_count = 0

        for i in range(n):
            station = random.choice(station_list)
            district = station.district
            region = station.region
            category = random.choice(cats)
            base_lat, base_lon = GPS_COORDS.get(district.name, (1.0, 32.0))

            days_offset = random.randint(0, 560)
            report_date = start_date + timedelta(days=days_offset)
            occur_date = report_date - timedelta(days=random.randint(0, 3))
            arrested = random.random() < 0.4
            status = random.choices(statuses, weights=[30, 25, 20, 10, 15])[0]
            convicted = status in ['closed', 'court'] and arrested and random.random() < 0.3

            case = CrimeCase(
                station=station, district=district, region=region, category=category,
                date_reported=report_date, date_occurred=occur_date,
                victim_name=random.choice(VICTIM_NAMES),
                victim_gender=random.choice(genders),
                victim_age=random.randint(5, 75),
                suspect_name=random.choice(SUSPECT_NAMES) if random.random() > 0.3 else '',
                suspect_gender=random.choice(genders),
                suspect_arrested=arrested,
                status=status,
                investigating_officer=random.choice(OFFICERS),
                village=random.choice(VILLAGES),
                latitude=base_lat + random.uniform(-0.08, 0.08),
                longitude=base_lon + random.uniform(-0.08, 0.08),
                narrative=f"Crime reported at {random.choice(VILLAGES)} area. Officers responded and documented the incident.",
                charged_in_court=convicted or (status == 'court'),
                convicted=convicted,
                created_by=admin_user,
            )
            case.save()
            created_count += 1

        self.stdout.write(self.style.SUCCESS(f'  ✓ {created_count} crime cases'))
        self.stdout.write(self.style.SUCCESS('\n=== Seeding Complete! ==='))
        self.stdout.write('')
        self.stdout.write('Login Credentials:')
        self.stdout.write('  Super Admin    → admin / Admin@2024')
        self.stdout.write('  Regional Officer → regional_officer / Demo@2024')
        self.stdout.write('  District Officer → district_officer / Demo@2024')
        self.stdout.write('  Station Registrar → registrar / Demo@2024')
