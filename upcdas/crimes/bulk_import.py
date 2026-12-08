"""CSV / Excel bulk-import helpers for crime cases and offence catalogues.

The importers are deliberately tolerant about column order and accept a few
common header aliases.  Every row is validated and saved on its own, so one
bad row never discards the rest of the file.  Row-level problems are returned
to the caller and shown in the upload page.
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import transaction

from core.models import District, PoliceStation, Region
from .models import CrimeCase, CrimeCategory, Offence

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ROWS = 5000

CSV_CONTENT_TYPE = 'text/csv; charset=utf-8'
XLSX_CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


class ImportFileError(Exception):
    """Raised when the uploaded file cannot be read at all."""


# ── Column definitions ────────────────────────────────────────────────────────
# (label, canonical key, sample value)
CASE_COLUMNS = [
    ('Case Number', 'case_number', 'UPF-2026-SAMPLE1'),
    ('Date Reported', 'date_reported', date.today().isoformat()),
    ('Date Occurred', 'date_occurred', (date.today() - timedelta(days=1)).isoformat()),
    ('Time Occurred', 'time_occurred', '19:30'),
    ('Region', 'region', 'Central'),
    ('District', 'district', 'Kampala'),
    ('Station', 'station', 'Kampala District Headquarters'),
    ('Offence', 'offence', 'Traffic Offence'),
    ('Category', 'category', 'Speeding (exceeding posted speed limits)'),
    ('Time Of Day', 'time_of_day', 'evening'),
    ('Weapon Type', 'weapon_type', 'none'),
    ('Status', 'status', 'open'),
    ('Victim Name', 'victim_name', 'John Okello'),
    ('Victim Gender', 'victim_gender', 'male'),
    ('Victim Age', 'victim_age', 34),
    ('Victim Occupation', 'victim_occupation', 'Driver'),
    ('Victim Contact', 'victim_contact', '+256700000000'),
    ('Victim Nationality', 'victim_nationality', 'Ugandan'),
    ('Suspect Name', 'suspect_name', 'Patrick Oryema'),
    ('Suspect Gender', 'suspect_gender', 'male'),
    ('Suspect Age', 'suspect_age', 29),
    ('Suspect Description', 'suspect_description', 'Commercial driver'),
    ('Suspect Arrested', 'suspect_arrested', 'Yes'),
    ('Village', 'village', 'Kisenyi'),
    ('Parish', 'parish', 'Central Parish'),
    ('Sub County', 'sub_county', 'Central'),
    ('Latitude', 'latitude', 0.3476),
    ('Longitude', 'longitude', 32.5825),
    ('Investigating Officer', 'investigating_officer', 'IP Okello Richard'),
    ('Investigating Officer Rank', 'investigating_officer_rank', 'IP'),
    ('Narrative', 'narrative', 'Sample row - replace with the real case details.'),
    ('Witnesses', 'witnesses', '2 witnesses recorded at the scene.'),
    ('Property Lost', 'property_lost', ''),
    ('Property Value', 'property_value', ''),
    ('Property Recovered', 'property_recovered', 'No'),
    ('Charged In Court', 'charged_in_court', 'No'),
    ('Court Outcome', 'court_outcome', ''),
    ('Convicted', 'convicted', 'No'),
]

CATEGORY_COLUMNS = [
    ('Name', 'name', 'Road Traffic Offences'),
    ('Code', 'code', 'RTO'),
    ('Description', 'description', 'Sample description - replace with the real one.'),
    ('Severity', 'severity', 'medium'),
    ('Active', 'is_active', 'Yes'),
]

OFFENCE_COLUMNS = [
    ('Offence', 'crime_offence', 'Traffic Offence'),
    ('Name', 'name', 'Sample traffic category'),
    ('Penal Code', 'penal_code', 'TRSA S.99'),
    ('Description', 'description', 'Sample row - replace with the real one.'),
]


CASE_HEADER_ALIASES = {
    'case_no': 'case_number',
    'case_id': 'case_number',
    'case': 'case_number',
    'reported_date': 'date_reported',
    'date': 'date_reported',
    'occurred_date': 'date_occurred',
    'time': 'time_occurred',
    'police_station': 'station',
    'crime_offence': 'offence',
    'crime_type': 'offence',
    'offence_name': 'offence',
    'crime_category': 'offence',
    'sub_category': 'category',
    'specific_offence': 'category',
    'charge': 'category',
    'category_name': 'category',
    'tod': 'time_of_day',
    'weapon': 'weapon_type',
    'victim_sex': 'victim_gender',
    'suspect_sex': 'suspect_gender',
    'officer': 'investigating_officer',
    'officer_rank': 'investigating_officer_rank',
    'subcounty': 'sub_county',
    'lat': 'latitude',
    'lon': 'longitude',
    'lng': 'longitude',
    'value': 'property_value',
    'property': 'property_lost',
}

CATEGORY_HEADER_ALIASES = {
    'offence': 'name',
    'offence_name': 'name',
    'category': 'name',
    'category_name': 'name',
    'offence_code': 'code',
    'category_code': 'code',
    'active': 'is_active',
    'enabled': 'is_active',
    'risk': 'severity',
    'level': 'severity',
}

OFFENCE_HEADER_ALIASES = {
    'offence': 'crime_offence',
    'offence_name': 'crime_offence',
    'crime_offence': 'crime_offence',
    'parent_offence': 'crime_offence',
    'offence_type': 'crime_offence',
    'category': 'crime_offence',
    'category_name': 'name',
    'name': 'name',
    'specific_offence': 'name',
    'code': 'penal_code',
}

ALIAS_MAPS = {
    'cases': CASE_HEADER_ALIASES,
    'categories': CATEGORY_HEADER_ALIASES,
    'offences': OFFENCE_HEADER_ALIASES,
}

REQUIRED_HEADERS = {
    'cases': ['date_reported'],
    'categories': ['name'],
    'offences': ['crime_offence', 'name'],
}

HEADER_LABELS = {
    'date_reported': 'Date Reported',
    'name': 'Name',
    'crime_offence': 'Offence',
    'offence': 'Offence',
}


# ── Low-level parsing ─────────────────────────────────────────────────────────
def _normalise_header(value):
    text = str(value or '').strip().lower()
    text = re.sub(r'[^a-z0-9]+', '_', text).strip('_')
    return text


def _canonical_key(label):
    return _normalise_header(label)


def template_headers(kind):
    columns = _columns_for(kind)
    return [label for label, _, _ in columns]


def _columns_for(kind):
    if kind == 'cases':
        return CASE_COLUMNS
    if kind == 'categories':
        return CATEGORY_COLUMNS
    if kind == 'offences':
        return OFFENCE_COLUMNS
    raise ValueError(f'Unknown import kind: {kind}')


def _empty_result():
    return {
        'created': 0,
        'updated': 0,
        'skipped': 0,
        'total': 0,
        'errors': [],
    }


def _read_bytes(upload):
    try:
        raw = upload.read()
    except Exception as exc:  # pragma: no cover - defensive
        raise ImportFileError('The uploaded file could not be read.') from exc
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportFileError(
            f'The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB. '
            'Split it into smaller uploads.'
        )
    if not raw:
        raise ImportFileError('The uploaded file is empty.')
    return raw


def _read_tabular(upload):
    """Return ``(headers, [(row_number, values), ...])`` from a CSV/XLSX file."""
    raw = _read_bytes(upload)
    suffix = Path(getattr(upload, 'name', '') or '').suffix.lower()

    if suffix in ('.csv', '.txt'):
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('latin-1')
        all_rows = list(csv.reader(io.StringIO(text)))
        if not all_rows:
            raise ImportFileError('The CSV file is empty.')
        headers = all_rows[0]
        rows = [
            (number, tuple(values))
            for number, values in enumerate(all_rows[1:], start=2)
            if any(str(value).strip() for value in values)
        ]
    elif suffix in ('.xlsx', '.xlsm'):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover - openpyxl is a project dependency
            raise ImportFileError('Excel uploads need the openpyxl package.') from exc
        try:
            workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception as exc:
            raise ImportFileError(
                'The Excel file could not be read. Save it as .xlsx and try again.'
            ) from exc
        try:
            sheet = workbook.active
            iterator = sheet.iter_rows(values_only=True)
            headers = next(iterator, None)
            if headers is None:
                raise ImportFileError('The Excel file has no header row.')
            rows = []
            for number, values in enumerate(iterator, start=2):
                if values is None:
                    continue
                if not any(str(value).strip() for value in values if value is not None):
                    continue
                rows.append((number, tuple(values)))
        finally:
            workbook.close()
    else:
        raise ImportFileError(
            'Unsupported file type. Upload a .csv, .xlsx or .xlsm file.'
        )

    if len(rows) > MAX_ROWS:
        raise ImportFileError(
            f'The file has more than {MAX_ROWS:,} data rows. Split it into smaller uploads.'
        )
    return headers, rows


def _canonicalise(headers, rows, alias_map):
    canonical_headers = []
    seen = set()
    for header in headers:
        key = _canonical_key(header)
        if not key:
            continue
        canonical = alias_map.get(key, key)
        if canonical in seen:
            raise ImportFileError(f'Duplicate column "{header}" in the header row.')
        seen.add(canonical)
        canonical_headers.append(canonical)

    canonical_rows = []
    for number, values in rows:
        row = {}
        for index, canonical in enumerate(canonical_headers):
            if index >= len(values):
                continue
            value = values[index]
            if value is None:
                value = ''
            if str(value).strip() == '' and canonical in row:
                continue
            row[canonical] = value
        canonical_rows.append((number, row))
    return canonical_headers, canonical_rows


def prepare_upload(upload, kind):
    alias_map = ALIAS_MAPS.get(kind)
    if alias_map is None:
        raise ValueError(f'Unknown import kind: {kind}')
    headers, raw_rows = _read_tabular(upload)
    canonical_headers, rows = _canonicalise(headers, raw_rows, alias_map)
    if not rows:
        raise ImportFileError('The file has a header row but no data rows.')

    missing = [key for key in REQUIRED_HEADERS[kind] if key not in canonical_headers]
    if missing:
        labels = ', '.join(HEADER_LABELS.get(key, key) for key in missing)
        raise ImportFileError(f'The file is missing a required column: {labels}.')
    return canonical_headers, rows


# ── Value helpers ─────────────────────────────────────────────────────────────
def _text(row, key):
    value = row.get(key)
    if value is None:
        return ''
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M')
    return str(value).strip()


def _parse_date(value):
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d', '%d.%m.%Y',
                '%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f'Invalid date "{text}". Use YYYY-MM-DD (or DD/MM/YYYY).')


def _parse_time(value):
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.time().replace(second=0, microsecond=0)
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, (int, float)) and 0 <= value < 1:
        total_minutes = int(round(value * 24 * 60)) % (24 * 60)
        return time(total_minutes // 60, total_minutes % 60)
    text = str(value).strip()
    if not text:
        return None
    for fmt in ('%H:%M', '%H:%M:%S', '%I:%M %p', '%I:%M%p'):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    raise ValueError(f'Invalid time "{text}". Use HH:MM (24-hour).')


def _parse_int(value, label, minimum=0, maximum=130):
    if value is None or value == '':
        return None
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{label} must be a whole number.') from exc
    if number < minimum or number > maximum:
        raise ValueError(f'{label} must be between {minimum} and {maximum}.')
    return number


def _parse_float(value, label):
    if value is None or value == '':
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{label} must be a number.') from exc


def _parse_decimal(value, label):
    if value is None or value == '':
        return None
    text = str(value).replace(',', '').strip()
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f'{label} must be a number.') from exc
    if number < 0:
        raise ValueError(f'{label} cannot be negative.')
    if number >= Decimal('10000000000'):
        raise ValueError(f'{label} is too large.')
    return number.quantize(Decimal('0.01'))


def _parse_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None or value == '':
        return default
    text = str(value).strip().lower()
    if text in {'1', 'yes', 'y', 'true', 't', 'arrested', 'recovered', 'convicted', 'active', 'enabled'}:
        return True
    if text in {'0', 'no', 'n', 'false', 'f', 'not arrested', 'not recovered', 'inactive', 'disabled'}:
        return False
    raise ValueError(f'Invalid yes/no value "{value}". Use Yes or No.')


def _choice(value, choices, label, default=None):
    text = str(value or '').strip()
    if not text:
        return default
    keys = {key: key for key, _ in choices}
    labels = {str(display).strip().lower(): key for key, display in choices}
    lowered = text.lower()
    if lowered in keys:
        return lowered
    if lowered in labels:
        return labels[lowered]
    allowed = ', '.join(key for key, _ in choices)
    raise ValueError(f'Invalid {label} "{text}". Allowed values: {allowed}.')


def _time_band(hour):
    if hour >= 20 or hour <= 5:
        return 'night'
    if hour <= 11:
        return 'morning'
    if hour <= 16:
        return 'afternoon'
    return 'evening'


def _generate_code(model, name):
    base = re.sub(r'[^A-Z0-9]', '', str(name).upper())[:8] or 'CAT'
    code = base
    counter = 1
    while model.objects.filter(code__iexact=code).exists():
        suffix = str(counter)
        code = base[: max(1, 10 - len(suffix))] + suffix
        counter += 1
    return code


# ── Lookup context ────────────────────────────────────────────────────────────
def _scoped_stations(user):
    stations = PoliceStation.objects.select_related('district', 'region')
    if user is not None:
        if getattr(user, 'is_station_registrar', False) and user.station_id:
            stations = stations.filter(pk=user.station_id)
        elif getattr(user, 'is_district', False) and user.district_id:
            stations = stations.filter(district_id=user.district_id)
        elif getattr(user, 'is_regional', False) and user.region_id:
            stations = stations.filter(region_id=user.region_id)
    return stations


def _case_context(user):
    from core.access import scope_districts, scope_regions

    stations = list(_scoped_stations(user))
    regions = list(scope_regions(Region.objects.all(), user))
    districts = list(scope_districts(District.objects.select_related('region'), user))
    categories = list(CrimeCategory.objects.all())
    offences = list(Offence.objects.select_related('category').all())

    region_by_key = {}
    for region in regions:
        region_by_key[region.name.strip().lower()] = region
        region_by_key[region.code.strip().lower()] = region

    districts_by_name = defaultdict(list)
    for district in districts:
        districts_by_name[district.name.strip().lower()].append(district)

    stations_by_key = {}
    for station in stations:
        stations_by_key.setdefault(station.name.strip().lower(), station)
        stations_by_key.setdefault(station.code.strip().lower(), station)

    categories_by_key = {}
    for category in categories:
        categories_by_key[category.name.strip().lower()] = category
        if category.code:
            categories_by_key[category.code.strip().lower()] = category

    offences_by_name = defaultdict(list)
    for offence in offences:
        offences_by_name[offence.name.strip().lower()].append(offence)

    return {
        'region_by_key': region_by_key,
        'districts_by_name': districts_by_name,
        'stations_by_key': stations_by_key,
        'categories_by_key': categories_by_key,
        'offences_by_name': offences_by_name,
    }


# ── Case import ───────────────────────────────────────────────────────────────
def _resolve_location(row, context):
    station_name = _text(row, 'station')
    district_name = _text(row, 'district')
    region_name = _text(row, 'region')
    station = context['stations_by_key'].get(station_name.lower()) if station_name else None
    if station_name and station is None:
        raise ValueError(
            f'Station "{station_name}" was not found or is outside your area. '
            'Check the spelling or use one from the template reference sheet.'
        )

    district = station.district if station else None

    if district_name:
        matches = context['districts_by_name'].get(district_name.lower(), [])
        if region_name:
            region = context['region_by_key'].get(region_name.lower())
            if region is not None:
                matches = [item for item in matches if item.region_id == region.pk] or matches
        if not matches:
            raise ValueError(f'District "{district_name}" was not found.')
        if district is not None and matches[0].pk != district.pk:
            raise ValueError(
                f'District "{district_name}" does not match station "{station.name}" '
                f'({district.name} district).'
            )
        district = district or matches[0]

    if district is None:
        raise ValueError('A District or Station is required for every case.')

    if station is None:
        station = (
            PoliceStation.objects.filter(district=district)
            .order_by('station_type', 'name')
            .first()
        )
        if station is None:
            raise ValueError(
                f'District "{district.name}" has no police station yet. Add a station first.'
            )

    region = station.region
    if region_name:
        requested = context['region_by_key'].get(region_name.lower())
        if requested is not None and requested.pk != region.pk:
            raise ValueError(
                f'Region "{region_name}" does not match station "{station.name}" '
                f'({region.name} region).'
            )
    return station, district, region


def _resolve_offence(row, context):
    offence_name = _text(row, 'offence')
    category_name = _text(row, 'category')

    specific = None
    if category_name:
        matches = context['offences_by_name'].get(category_name.lower(), [])
        if not matches:
            raise ValueError(
                f'Category "{category_name}" was not found. Add it under Categories first.'
            )
        specific = matches[0]

    crime_category = None
    if offence_name:
        crime_category = context['categories_by_key'].get(offence_name.lower())
        if crime_category is None:
            raise ValueError(
                f'Offence "{offence_name}" was not found. Add it under Offences first.'
            )

    if specific is not None:
        if crime_category is not None and specific.category_id != crime_category.pk:
            raise ValueError(
                f'Category "{specific.name}" belongs to offence '
                f'"{specific.category.name}", not "{crime_category.name}".'
            )
        crime_category = crime_category or specific.category

    if crime_category is None:
        raise ValueError('An Offence (broad crime type) is required for every case.')

    return crime_category, specific


def _create_case(row, context, user):
    station, district, region = _resolve_location(row, context)
    crime_category, specific_offence = _resolve_offence(row, context)

    reported = _parse_date(row.get('date_reported'))
    if reported is None:
        raise ValueError('Date Reported is required.')
    occurred = _parse_date(row.get('date_occurred')) or reported
    if occurred > reported:
        raise ValueError('Date Occurred cannot be after Date Reported.')

    occurred_time = _parse_time(row.get('time_occurred'))
    time_of_day = _choice(
        row.get('time_of_day'), CrimeCase.TIME_BAND_CHOICES, 'Time Of Day', default=''
    )
    if not time_of_day and occurred_time is not None:
        time_of_day = _time_band(occurred_time.hour)

    status = _choice(
        row.get('status'), CrimeCase.STATUS_CHOICES, 'Status', default=CrimeCase.STATUS_OPEN
    )
    weapon = _choice(
        row.get('weapon_type'), CrimeCase.WEAPON_TYPE_CHOICES, 'Weapon Type', default='none'
    )
    victim_gender = _choice(
        row.get('victim_gender'), CrimeCase.GENDER_CHOICES, 'Victim Gender', default='unknown'
    )
    suspect_gender = _choice(
        row.get('suspect_gender'), CrimeCase.GENDER_CHOICES, 'Suspect Gender', default='unknown'
    )

    latitude = _parse_float(row.get('latitude'), 'Latitude')
    longitude = _parse_float(row.get('longitude'), 'Longitude')
    if latitude is not None and not -90 <= latitude <= 90:
        raise ValueError('Latitude must be between -90 and 90.')
    if longitude is not None and not -180 <= longitude <= 180:
        raise ValueError('Longitude must be between -180 and 180.')

    case_number = _text(row, 'case_number')
    if len(case_number) > 30:
        raise ValueError('Case Number must be 30 characters or fewer.')
    if case_number and CrimeCase.objects.filter(case_number=case_number).exists():
        raise ValueError(f'Case number "{case_number}" already exists.')

    victim_contact = _text(row, 'victim_contact')
    if len(victim_contact) > 30:
        raise ValueError('Victim Contact must be 30 characters or fewer.')
    investigating_rank = _text(row, 'investigating_officer_rank')
    if len(investigating_rank) > 50:
        raise ValueError('Investigating Officer Rank must be 50 characters or fewer.')

    case = CrimeCase(
        case_number=case_number,
        station=station,
        district=district,
        region=region,
        category=crime_category,
        offence=specific_offence,
        date_reported=reported,
        date_occurred=occurred,
        time_occurred=occurred_time,
        time_of_day=time_of_day,
        weapon_type=weapon,
        victim_name=_text(row, 'victim_name'),
        victim_gender=victim_gender,
        victim_age=_parse_int(row.get('victim_age'), 'Victim Age'),
        victim_occupation=_text(row, 'victim_occupation'),
        victim_contact=victim_contact,
        victim_nationality=_text(row, 'victim_nationality') or 'Ugandan',
        suspect_name=_text(row, 'suspect_name'),
        suspect_gender=suspect_gender,
        suspect_age=_parse_int(row.get('suspect_age'), 'Suspect Age'),
        suspect_description=_text(row, 'suspect_description'),
        suspect_arrested=_parse_bool(row.get('suspect_arrested'), default=False),
        village=_text(row, 'village'),
        parish=_text(row, 'parish'),
        sub_county=_text(row, 'sub_county'),
        latitude=latitude,
        longitude=longitude,
        status=status,
        investigating_officer=_text(row, 'investigating_officer'),
        investigating_officer_rank=investigating_rank,
        narrative=_text(row, 'narrative'),
        witnesses=_text(row, 'witnesses'),
        property_lost=_text(row, 'property_lost'),
        property_value=_parse_decimal(row.get('property_value'), 'Property Value'),
        property_recovered=_parse_bool(row.get('property_recovered'), default=False),
        charged_in_court=_parse_bool(row.get('charged_in_court'), default=False),
        court_outcome=_text(row, 'court_outcome'),
        convicted=_parse_bool(row.get('convicted'), default=False),
        created_by=user,
    )
    case.save()
    return case


def import_cases(upload, user=None):
    _, rows = prepare_upload(upload, 'cases')
    context = _case_context(user)
    result = _empty_result()
    result['total'] = len(rows)

    for number, row in rows:
        try:
            with transaction.atomic():
                _create_case(row, context, user)
            result['created'] += 1
        except Exception as exc:  # row-level validation or database error
            result['errors'].append((number, str(exc)))
    return result


# ── Crime offence (CrimeCategory) import ─────────────────────────────────────
def _upsert_crime_category(row, update_existing):
    name = _text(row, 'name')
    if not name:
        raise ValueError('Name is required.')
    if len(name) > 100:
        raise ValueError('Name must be 100 characters or fewer.')
    code = _text(row, 'code').upper()
    if code and len(code) > 10:
        raise ValueError('Code must be 10 characters or fewer.')
    description = _text(row, 'description')
    severity = _choice(
        row.get('severity'), CrimeCategory.SEVERITY_CHOICES, 'Severity', default='medium'
    )
    is_active = _parse_bool(row.get('is_active'), default=True)

    existing = CrimeCategory.objects.filter(name__iexact=name).first()
    if existing is not None:
        if not update_existing:
            return 'skipped'
        if code and CrimeCategory.objects.filter(code__iexact=code).exclude(pk=existing.pk).exists():
            raise ValueError(f'Code "{code}" is already used by another offence.')
        existing.name = name
        existing.description = description
        existing.severity = severity
        existing.is_active = is_active
        if code:
            existing.code = code
        elif not existing.code:
            existing.code = _generate_code(CrimeCategory, name)
        existing.save()
        return 'updated'

    if not code:
        code = _generate_code(CrimeCategory, name)
    elif CrimeCategory.objects.filter(code__iexact=code).exists():
        raise ValueError(f'Code "{code}" is already used by another offence.')

    CrimeCategory.objects.create(
        name=name,
        code=code,
        description=description,
        severity=severity,
        is_active=is_active,
    )
    return 'created'


def import_crime_categories(upload, update_existing=False):
    _, rows = prepare_upload(upload, 'categories')
    result = _empty_result()
    result['total'] = len(rows)

    for number, row in rows:
        try:
            with transaction.atomic():
                outcome = _upsert_crime_category(row, update_existing)
            if outcome == 'skipped':
                result['skipped'] += 1
            else:
                result[outcome] += 1
        except Exception as exc:
            result['errors'].append((number, str(exc)))
    return result


# ── Specific offence (Offence) import ───────────────────────────────────────
def _upsert_offence(row, context, update_existing):
    parent_name = _text(row, 'crime_offence')
    name = _text(row, 'name')
    if not parent_name:
        raise ValueError('Offence (the broad crime type) is required.')
    if not name:
        raise ValueError('Name is required.')
    if len(name) > 150:
        raise ValueError('Name must be 150 characters or fewer.')

    parent = context['categories_by_key'].get(parent_name.lower())
    if parent is None:
        raise ValueError(
            f'Offence "{parent_name}" was not found. Add it under Offences first.'
        )

    penal_code = _text(row, 'penal_code')
    if len(penal_code) > 30:
        raise ValueError('Penal Code must be 30 characters or fewer.')
    description = _text(row, 'description')

    existing = Offence.objects.filter(category=parent, name__iexact=name).first()
    if existing is not None:
        if not update_existing:
            return 'skipped'
        existing.name = name
        existing.penal_code = penal_code
        existing.description = description
        existing.save()
        return 'updated'

    Offence.objects.create(
        category=parent,
        name=name,
        penal_code=penal_code,
        description=description,
    )
    return 'created'


def import_offences(upload, update_existing=False):
    _, rows = prepare_upload(upload, 'offences')
    categories = list(CrimeCategory.objects.all())
    context = {
        'categories_by_key': {
            key: category
            for category in categories
            for key in (
                (category.name.strip().lower(),)
                + ((category.code.strip().lower(),) if category.code else ())
            )
        }
    }
    result = _empty_result()
    result['total'] = len(rows)

    for number, row in rows:
        try:
            with transaction.atomic():
                outcome = _upsert_offence(row, context, update_existing)
            if outcome == 'skipped':
                result['skipped'] += 1
            else:
                result[outcome] += 1
        except Exception as exc:
            result['errors'].append((number, str(exc)))
    return result


# ── Template builders ─────────────────────────────────────────────────────────
TEMPLATE_FILENAMES = {
    'cases': 'upcdas_crime_cases_bulk_template',
    'categories': 'upcdas_offences_bulk_template',
    'offences': 'upcdas_categories_bulk_template',
}

TEMPLATE_TITLES = {
    'cases': 'Cases',
    'categories': 'Offences',
    'offences': 'Categories',
}

INSTRUCTIONS = {
    'cases': [
        'One crime case per row. Keep the column headings in the first row.',
        'Required: Date Reported. Every case also needs an existing Station (or District) and an Offence.',
        'Dates accept YYYY-MM-DD (recommended) or DD/MM/YYYY. Times use HH:MM (24-hour).',
        'Offence means the broad crime type (e.g. Traffic Offence). Category means the specific charge (e.g. Speeding).',
        'Station, District, Region, Offence and Category are matched by name or code.',
        'If Station is supplied, District and Region are taken from it. You may leave all three blank only if District is supplied.',
        'Yes/No fields accept Yes/No, True/False or 1/0. Empty optional fields are allowed.',
        f'Maximum {MAX_ROWS:,} rows per upload and {MAX_UPLOAD_BYTES // (1024 * 1024)} MB per file.',
        'Use the reference sheets in this workbook to copy valid names. Replace the sample row before uploading.',
    ],
    'categories': [
        'One broad offence per row (the items shown on the Offences page).',
        'Name is required. Code is optional and is generated automatically when blank.',
        'Severity must be low, medium, high or critical. Active accepts Yes/No.',
        'Tick "Update existing records" to overwrite an offence with the same name.',
        f'Maximum {MAX_ROWS:,} rows per upload.',
    ],
    'offences': [
        'One specific category/charge per row (the items shown on the Categories page).',
        'Offence must match an existing broad offence (see the Offences reference sheet).',
        'Name is required. Penal Code and Description are optional.',
        'Tick "Update existing records" to overwrite a category with the same name under the same offence.',
        f'Maximum {MAX_ROWS:,} rows per upload.',
    ],
}


def _style_sheet(sheet):
    from openpyxl.styles import Alignment, Font, PatternFill

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(fill_type='solid', fgColor='1B3A6B')
    centre = Alignment(horizontal='center', vertical='center')
    for cell in sheet[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = centre
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        values = [str(cell.value or '') for cell in column[:50]]
        width = min(42, max(12, max((len(value) for value in values), default=10) + 2))
        sheet.column_dimensions[column[0].column_letter].width = width


def _add_instructions(wb, kind):
    from openpyxl.styles import Font

    sheet = wb.create_sheet('Instructions')
    sheet.append(['CDCAS bulk upload – instructions'])
    sheet['A1'].font = Font(bold=True, size=14, color='1B3A6B')
    sheet.append([])
    for line in INSTRUCTIONS[kind]:
        sheet.append([line])
    sheet.column_dimensions['A'].width = 110


def _add_reference_sheet(wb, title, headers, rows):
    sheet = wb.create_sheet(title[:31])
    sheet.append(headers)
    for row in rows:
        sheet.append(list(row))
    _style_sheet(sheet)


def _add_case_references(wb):
    _add_reference_sheet(
        wb, 'Regions', ['Name', 'Code'],
        [(region.name, region.code) for region in Region.objects.order_by('name')],
    )
    _add_reference_sheet(
        wb, 'Districts', ['Name', 'Region'],
        [
            (district.name, district.region.name)
            for district in District.objects.select_related('region').order_by('name')
        ],
    )
    _add_reference_sheet(
        wb, 'Stations', ['Name', 'Code', 'District', 'Region'],
        [
            (station.name, station.code, station.district.name, station.region.name)
            for station in PoliceStation.objects.select_related('district', 'region')
            .order_by('name')
        ],
    )
    _add_reference_sheet(
        wb, 'Offences', ['Name', 'Code', 'Severity'],
        [
            (category.name, category.code, category.get_severity_display())
            for category in CrimeCategory.objects.order_by('name')
        ],
    )
    _add_reference_sheet(
        wb, 'Categories', ['Category', 'Offence'],
        [
            (offence.name, offence.category.name)
            for offence in Offence.objects.select_related('category').order_by(
                'category__name', 'name'
            )
        ],
    )


def _add_catalogue_references(wb, kind):
    if kind == 'categories':
        _add_reference_sheet(
            wb, 'Existing offences', ['Name', 'Code', 'Severity', 'Active'],
            [
                (
                    category.name,
                    category.code,
                    category.get_severity_display(),
                    'Yes' if category.is_active else 'No',
                )
                for category in CrimeCategory.objects.order_by('name')
            ],
        )
    else:
        _add_reference_sheet(
            wb, 'Offences', ['Name', 'Code'],
            [
                (category.name, category.code)
                for category in CrimeCategory.objects.order_by('name')
            ],
        )
        _add_reference_sheet(
            wb, 'Existing categories', ['Offence', 'Category', 'Penal Code'],
            [
                (offence.category.name, offence.name, offence.penal_code)
                for offence in Offence.objects.select_related('category').order_by(
                    'category__name', 'name'
                )
            ],
        )


def build_template(kind, fmt='xlsx'):
    columns = _columns_for(kind)
    if kind not in TEMPLATE_FILENAMES:
        raise ValueError(f'Unknown import kind: {kind}')
    fmt = (fmt or 'xlsx').lower()
    filename = TEMPLATE_FILENAMES[kind]

    if fmt == 'csv':
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow([label for label, _, _ in columns])
        writer.writerow([value for _, _, value in columns])
        return (
            buffer.getvalue().encode('utf-8-sig'),
            CSV_CONTENT_TYPE,
            f'{filename}.csv',
        )
    if fmt != 'xlsx':
        raise ValueError('Template format must be xlsx or csv.')

    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = TEMPLATE_TITLES[kind]
    sheet.append([label for label, _, _ in columns])
    sheet.append([value for _, _, value in columns])
    _style_sheet(sheet)
    _add_instructions(workbook, kind)
    if kind == 'cases':
        _add_case_references(workbook)
    else:
        _add_catalogue_references(workbook, kind)

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue(), XLSX_CONTENT_TYPE, f'{filename}.xlsx'
