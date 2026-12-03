"""Offline, data-aware assistant for the UPCDAS interface.

The assistant answers questions using only the records the signed-in officer is
allowed to see. It is deliberately deterministic: a station with no internet
connection still gets useful answers, and every figure can be traced back to a
database query rather than being invented by a language model.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urlencode

from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from ai_engine.models import CasePrediction
from ai_engine.services.scoping import (
    can_view_intelligence,
    scoped_alerts,
    scoped_cases,
    scoped_hotspots,
    scoped_offenders,
    scoped_patrol_plans,
    scoped_regions,
)
from crimes.models import CrimeCase, CrimeCategory

DAY_NAMES = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')

STATUS_LABELS = dict(CrimeCase.STATUS_CHOICES)

STATUS_KEYWORDS = {
    'open': ('open',),
    'active': ('under investigation', 'investigating', 'active'),
    'pending': ('pending',),
    'court': ('court', 'before court', 'in court'),
    'closed': ('closed', 'disposed', 'resolved'),
    'appealed': ('appeal', 'appealed'),
}

MAX_QUESTION_LENGTH = 600

DEFAULT_SUGGESTIONS = [
    'How many cases are open?',
    'Where are the current hotspots?',
    'Show recent cases',
    'What patrol windows are planned?',
]

GREETING_RE = re.compile(r'^(hi|hello|hey|good\s+(morning|afternoon|evening)|greetings)\b', re.I)
THANKS_RE = re.compile(r'\b(thanks|thank you|asante|webale)\b', re.I)
CASE_NUMBER_RE = re.compile(r'\bUPF-\d{4}-[A-Z0-9]{6}\b', re.I)


def _scope_label(user) -> str:
    if user.is_regional and user.region_id:
        return f'{user.region.name} region'
    if user.is_district and user.district_id:
        return f'{user.district.name} district'
    if user.is_station_registrar and user.station_id:
        return f'{user.station.name} station area'
    return 'Uganda'


def _scope_note(user) -> str:
    if user.is_super_admin or user.is_national or user.is_intelligence:
        return 'All national records are included.'
    return f'Figures are limited to your area: {_scope_label(user)}.'


def _fmt(value) -> str:
    return f'{value:,}'


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else (plural or singular + 's')


def _map_url(**params) -> str:
    url = reverse('crimes:crime_map')
    clean = {key: value for key, value in params.items() if value not in (None, '')}
    return f"{url}?{urlencode(clean)}" if clean else url


def _named_match(text: str, queryset, field='name'):
    """Return the longest object whose name appears as a whole phrase in text."""
    lowered = text.lower()
    matches = []
    for obj in queryset:
        name = getattr(obj, field)
        if not name:
            continue
        if re.search(r'(?<![a-z0-9])' + re.escape(name.lower()) + r'(?![a-z0-9])', lowered):
            matches.append(obj)
    if not matches:
        return None
    return max(matches, key=lambda obj: len(getattr(obj, field)))


def _status_match(text: str):
    lowered = text.lower()
    for status, phrases in STATUS_KEYWORDS.items():
        for phrase in phrases:
            if re.search(r'(?<![a-z])' + re.escape(phrase) + r'(?![a-z])', lowered):
                return status
    return None


def _period_match(text: str):
    """Parse a simple reporting period from natural language."""
    lowered = text.lower()
    today = timezone.localdate()

    days_match = re.search(r'(?:last|past|previous)\s+(\d{1,3})\s+days?', lowered)
    if days_match:
        days = max(1, min(int(days_match.group(1)), 3650))
        return today - timedelta(days=days), today, f'last {days} days'

    if re.search(r'\btoday\b', lowered):
        return today, today, 'today'
    if re.search(r'\b(yesterday)\b', lowered):
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday, 'yesterday'
    if re.search(r'\bthis week\b', lowered):
        start = today - timedelta(days=today.weekday())
        return start, today, 'this week'
    if re.search(r'\b(this month|current month)\b', lowered):
        return today.replace(day=1), today, 'this month'
    if re.search(r'\b(last month|previous month)\b', lowered):
        first_this_month = today.replace(day=1)
        last_month_end = first_this_month - timedelta(days=1)
        return last_month_end.replace(day=1), last_month_end, 'last month'
    if re.search(r'\b(this year|current year)\b', lowered):
        return today.replace(month=1, day=1), today, 'this year'
    if re.search(r'\b(last year|previous year)\b', lowered):
        last_year = today.year - 1
        return today.replace(year=last_year, month=1, day=1), today.replace(
            year=last_year, month=12, day=31
        ), 'last year'

    year_match = re.search(r'\b(20\d{2})\b', lowered)
    if year_match:
        year = int(year_match.group(1))
        if 2000 <= year <= today.year + 1:
            return today.replace(year=year, month=1, day=1), today.replace(
                year=year, month=12, day=31
            ), str(year)

    month_names = {
        'january': 1, 'february': 2, 'march': 3, 'april': 4, 'may': 5, 'june': 6,
        'july': 7, 'august': 8, 'september': 9, 'october': 10, 'november': 11,
        'december': 12,
    }
    month_match = re.search(
        r'\b(' + '|'.join(month_names) + r')\b(?:\s+(20\d{2}))?', lowered
    )
    if month_match:
        month = month_names[month_match.group(1)]
        year = int(month_match.group(2)) if month_match.group(2) else today.year
        start = today.replace(year=year, month=month, day=1)
        if month == 12:
            end = start.replace(year=year + 1, month=1, day=1) - timedelta(days=1)
        else:
            end = start.replace(month=month + 1, day=1) - timedelta(days=1)
        return start, end, f"{month_match.group(1).title()} {year}"

    return None, None, ''


def _apply_period(qs, start, end):
    if start and end:
        return qs.filter(date_reported__gte=start, date_reported__lte=end)
    return qs


def _top_values(qs, field, limit=1):
    return list(
        qs.values(field).annotate(count=Count('id')).order_by('-count')[:limit]
    )


def _status_breakdown(qs):
    counts = {row['status']: row['count'] for row in qs.values('status').annotate(count=Count('id'))}
    parts = [
        f'{STATUS_LABELS.get(status, status)}: {_fmt(count)}'
        for status, count in counts.items()
        if count
    ]
    return ', '.join(parts) if parts else 'no recorded cases'


def _recent_lines(qs, limit=4):
    rows = qs.select_related('category', 'district').order_by('-date_reported', '-pk')[:limit]
    return [
        f'• {case.case_number} — {case.category.name if case.category_id else "Unclassified"} '
        f'in {case.district.name if case.district_id else "unknown district"} '
        f'({STATUS_LABELS.get(case.status, case.status)}, {case.date_reported:%d %b %Y})'
        for case in rows
    ]


def _filter_description(district, region, category, status, period_label, text_query=''):
    """Describe the active filters without repeating the word "cases"."""
    parts = []
    if category:
        parts.append(category.name.lower())
    if district:
        parts.append(f'in {district.name} district')
    elif region:
        parts.append(f'in {region.name} region')
    if status:
        parts.append(f'with status {STATUS_LABELS.get(status, status).lower()}')
    if period_label:
        parts.append(f'for {period_label}')
    if text_query:
        parts.append(f'matching “{text_query}”')
    return ' '.join(parts)


def _filtered_answer(qs, description, user, district=None, region=None, category=None,
                     status=None):
    total = qs.count()
    if not total:
        actions = [{'label': 'Open the crime map', 'url': _map_url()}]
        return {
            'reply': (
                f'No {description} were found in {_scope_label(user)}.\n\n'
                'Try removing one filter, widening the date range, or checking the spelling.'
            ),
            'suggestions': ['Show all cases', 'Where are the current hotspots?', 'Show recent cases'],
            'actions': actions,
            'intent': 'filtered-cases',
        }

    lines = [
        f'{total} matching {_plural(total, "case")}'
        + (f' ({description})' if description else '') + '.',
        '',
        f'Status breakdown: {_status_breakdown(qs)}.',
    ]

    top_categories = _top_values(qs, 'category__name')
    top_districts = _top_values(qs, 'district__name')
    if top_categories:
        lines.append(f'Leading offence type: {top_categories[0]["category__name"]} '
                     f'({_fmt(top_categories[0]["count"])} cases).')
    if top_districts and not district:
        lines.append(f'Most affected district: {top_districts[0]["district__name"]} '
                     f'({_fmt(top_districts[0]["count"])} cases).')
    lines.append('')
    lines.append('Most recent:')
    lines.extend(_recent_lines(qs))
    lines.append('')
    lines.append(_scope_note(user))

    actions = [
        {'label': 'Open on the crime map', 'url': _map_url(
            district=district.pk if district else '',
            region=region.pk if region else '',
            category=category.pk if category else '',
            status=status or '',
        )},
        {'label': 'View all cases', 'url': reverse('crimes:case_list')},
    ]
    return {
        'reply': '\n'.join(lines),
        'suggestions': [
            'Show the hotspots in this selection',
            'How many of these are open?',
            'What patrols are planned?',
        ],
        'actions': actions,
        'intent': 'filtered-cases',
    }


def _overview_answer(qs, user):
    total = qs.count()
    if not total:
        return {
            'reply': (
                f'There are no crime cases recorded for {_scope_label(user)} yet.\n\n'
                'You can add a case from the Crime Cases page. Once cases are recorded, '
                'the map and intelligence screens will start showing data.'
            ),
            'suggestions': ['How do I add a case?', 'Open the crime map', 'Show help'],
            'actions': [
                {'label': 'Add a new case', 'url': reverse('crimes:case_create')},
                {'label': 'View cases', 'url': reverse('crimes:case_list')},
            ],
            'intent': 'overview',
        }

    top_categories = _top_values(qs, 'category__name')
    top_districts = _top_values(qs, 'district__name')
    top_regions = _top_values(qs, 'region__name')
    mapped = qs.filter(latitude__isnull=False, longitude__isnull=False).count()
    arrested = qs.filter(suspect_arrested=True).count()
    convicted = qs.filter(convicted=True).count()

    lines = [
        f'There are {_fmt(total)} crime cases recorded for {_scope_label(user)}.',
        '',
        f'Status: {_status_breakdown(qs)}.',
    ]
    if top_categories:
        lines.append(
            f'Most common offence: {top_categories[0]["category__name"]} '
            f'({_fmt(top_categories[0]["count"])} cases).'
        )
    if top_districts:
        lines.append(
            f'Most affected district: {top_districts[0]["district__name"]} '
            f'({_fmt(top_districts[0]["count"])} cases).'
        )
    if top_regions and not top_districts:
        lines.append(
            f'Most affected region: {top_regions[0]["region__name"]} '
            f'({_fmt(top_regions[0]["count"])} cases).'
        )
    lines.extend([
        f'Arrests recorded: {_fmt(arrested)}. Convictions recorded: {_fmt(convicted)}.',
        f'Cases with map coordinates: {_fmt(mapped)} of {_fmt(total)}.',
        '',
        _scope_note(user),
    ])

    return {
        'reply': '\n'.join(lines),
        'suggestions': ['Where are the current hotspots?', 'Show recent cases',
                        'What is the monthly trend?', 'How do I add a case?'],
        'actions': [
            {'label': 'Open the crime map', 'url': _map_url()},
            {'label': 'View cases', 'url': reverse('crimes:case_list')},
        ],
        'intent': 'overview',
    }


def _map_answer(user, district=None, region=None, category=None):
    cases = scoped_cases(user)
    if district:
        cases = cases.filter(district=district)
    if region:
        cases = cases.filter(region=region)
    if category:
        cases = cases.filter(category=category)

    total = cases.count()
    mapped = cases.filter(latitude__isnull=False, longitude__isnull=False).count()
    hotspots = scoped_hotspots(user)
    if district:
        hotspots = hotspots.filter(district=district)
    elif region:
        hotspots = hotspots.filter(region=region)
    hotspots = [
        hotspot for hotspot in hotspots.order_by('-risk_score')[:4]
        if hotspot.center_lat is not None and hotspot.center_lon is not None
    ]

    top_districts = _top_values(cases, 'district__name', 3)

    area = f'{district.name} district' if district else (
        f'{region.name} region' if region else _scope_label(user)
    )
    lines = [
        f'Crime map summary for {area}: {_fmt(total)} cases, '
        f'{_fmt(mapped)} of them mapped.',
    ]
    if top_districts:
        district_text = ', '.join(
            f'{row["district__name"]} ({_fmt(row["count"])})' for row in top_districts
        )
        lines.append(f'Districts with the most cases: {district_text}.')
    if hotspots:
        lines.append('')
        lines.append('Highest-risk hotspots:')
        for hotspot in hotspots:
            label = hotspot.district.name if hotspot.district_id else hotspot.region.name
            category_name = (
                hotspot.predicted_category.name if hotspot.predicted_category_id else 'Mixed offences'
            )
            window = f' Peak window: {hotspot.patrol_window}.' if hotspot.patrol_window else ''
            lines.append(
                f'• {label} — risk {hotspot.risk_score}/100, {category_name}, '
                f'{hotspot.risk_level} risk.{window}'
            )
    else:
        lines.append(
            'No intelligence hotspots have been generated for this area yet. '
            'An administrator can run the intelligence rebuild from the Intelligence Overview.'
        )
    lines.extend(['', _scope_note(user)])

    return {
        'reply': '\n'.join(lines),
        'suggestions': ['Show the top hotspot districts', 'What patrols are planned?',
                        'How many cases are open?'],
        'actions': [
            {'label': 'Open the crime map', 'url': _map_url(
                district=district.pk if district else '',
                region=region.pk if region else '',
                category=category.pk if category else '',
            )},
            {'label': 'Intelligence overview', 'url': reverse('intelligence:overview')},
        ],
        'intent': 'map',
    }


def _patrol_answer(user):
    plans = scoped_patrol_plans(user).order_by('-confidence')[:6]
    if not plans:
        return {
            'reply': (
                'No patrol windows have been generated yet. Patrol plans appear after the '
                'intelligence analysis has been rebuilt with enough case records.'
            ),
            'suggestions': ['Where are the current hotspots?', 'Show help'],
            'actions': [{'label': 'Open the patrol planner', 'url': reverse('intelligence:patrol')}],
            'intent': 'patrol',
        }

    lines = ['Planned patrol windows based on the latest analysis:']
    for plan in plans:
        day = DAY_NAMES[plan.day_of_week] if 0 <= plan.day_of_week < 7 else 'Unscheduled'
        category = plan.expected_category.name if plan.expected_category_id else 'General patrol'
        lines.append(
            f'• {plan.district.name} — {day} {plan.hour_start:02d}:00–'
            f'{plan.hour_end:02d}:59, {category}, {plan.priority} priority.'
        )
    lines.extend(['', _scope_note(user)])
    return {
        'reply': '\n'.join(lines),
        'suggestions': ['Where are the current hotspots?', 'Show urgent alerts',
                        'How many cases are open?'],
        'actions': [{'label': 'Open the patrol planner', 'url': reverse('intelligence:patrol')}],
        'intent': 'patrol',
    }


def _alert_answer(user):
    alerts = scoped_alerts(user)
    pending = alerts.filter(status='pending')
    urgent = pending.filter(priority='urgent').count()
    priority = pending.filter(priority='priority').count()
    total_pending = pending.count()
    if not total_pending:
        return {
            'reply': f'There are no pending alerts for {_scope_label(user)}.',
            'suggestions': ['Where are the current hotspots?', 'Show recent cases'],
            'actions': [{'label': 'Open the alert queue', 'url': reverse('intelligence:alerts')}],
            'intent': 'alerts',
        }
    lines = [
        f'{total_pending} pending {_plural(total_pending, "alert")} for {_scope_label(user)}.',
        f'Urgent: {urgent}. Priority: {priority}.',
    ]
    sample = list(pending.order_by('-priority_score', '-created_at')[:4])
    if sample:
        lines.append('')
        lines.append('Most pressing:')
        for alert in sample:
            lines.append(f'• {alert.get_priority_display()}: {alert.message}')
    lines.extend(['', _scope_note(user)])
    return {
        'reply': '\n'.join(lines),
        'suggestions': ['Show the hotspots', 'What patrols are planned?', 'Show help'],
        'actions': [{'label': 'Open the alert queue', 'url': reverse('intelligence:alerts')}],
        'intent': 'alerts',
    }


def _offender_answer(user):
    offenders = scoped_offenders(user).order_by('-risk_probability')[:5]
    if not offenders:
        return {
            'reply': (
                f'No repeat-offender profiles have been generated for {_scope_label(user)} yet.'
            ),
            'suggestions': ['Show recent cases', 'Show help'],
            'actions': [{'label': 'Open repeat offenders', 'url': reverse('intelligence:offenders')}],
            'intent': 'offenders',
        }
    lines = [f'Repeat-offender profiles for {_scope_label(user)}:']
    for offender in offenders:
        name = offender.full_name or offender.profile_reference
        district = offender.district.name if offender.district_id else 'district not recorded'
        lines.append(
            f'• {name} — {offender.repeat_offender_count} linked cases, '
            f'risk {offender.risk_level}, {district}'
            + (' · wanted' if offender.wanted else '')
        )
    lines.extend(['', _scope_note(user)])
    return {
        'reply': '\n'.join(lines),
        'suggestions': ['Show urgent alerts', 'Where are the hotspots?', 'Show help'],
        'actions': [{'label': 'Open repeat offenders', 'url': reverse('intelligence:offenders')}],
        'intent': 'offenders',
    }


def _recent_answer(user):
    cases = scoped_cases(user)
    total = cases.count()
    if not total:
        return _overview_answer(cases, user)
    lines = [f'Most recent cases for {_scope_label(user)}:']
    lines.extend(_recent_lines(cases, limit=6))
    lines.extend(['', _scope_note(user)])
    return {
        'reply': '\n'.join(lines),
        'suggestions': ['How many cases are open?', 'Where are the current hotspots?',
                        'What is the monthly trend?'],
        'actions': [
            {'label': 'View all cases', 'url': reverse('crimes:case_list')},
            {'label': 'Open the crime map', 'url': _map_url()},
        ],
        'intent': 'recent',
    }


def _last_months(anchor, count=6):
    """Return [(year, month)] for the months ending at anchor, oldest first."""
    months = []
    year, month = anchor.year, anchor.month
    for _ in range(count):
        months.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    months.reverse()
    return months


def _trend_answer(user):
    cases = scoped_cases(user)
    today = timezone.localdate()

    counts = {
        (row['date_reported__year'], row['date_reported__month']): row['count']
        for row in cases.values(
            'date_reported__year', 'date_reported__month'
        ).annotate(count=Count('id'))
    }
    months = _last_months(today)
    values = [counts.get((y, m), 0) for y, m in months]

    # If the last six calendar months are empty but older records exist, show the
    # six months leading up to the latest record instead, so the answer is useful
    # for datasets that are not updated in real time.
    anchored_to_latest = False
    latest = None
    if not any(values) and cases.exists():
        latest = cases.order_by('-date_reported').values_list(
            'date_reported', flat=True
        ).first()
        if latest:
            months = _last_months(latest)
            values = [counts.get((y, m), 0) for y, m in months]
            anchored_to_latest = True

    labels = [
        f'{date(y, m, 1):%b %Y}' for y, m in months
    ]

    lines = [f'Monthly case trend for {_scope_label(user)} (last six months):']
    lines.extend(f'• {label}: {_fmt(value)} cases' for label, value in zip(labels, values))
    if anchored_to_latest and latest:
        lines.append('')
        lines.append(
            f'No cases were reported in the most recent six months, so this shows '
            f'the six months ending {latest:%b %Y}, when the latest record was filed.'
        )
    if len(values) >= 2:
        change = values[-1] - values[-2]
        direction = 'increase' if change > 0 else ('decrease' if change < 0 else 'no change')
        lines.append('')
        lines.append(
            f'Compared with last month there is {direction} of {abs(change)} '
            f'{_plural(abs(change), "case")}.'
        )
    lines.extend(['', _scope_note(user)])
    return {
        'reply': '\n'.join(lines),
        'suggestions': ['Where are the current hotspots?', 'How many cases are open?',
                        'Show recent cases'],
        'actions': [
            {'label': 'Open crime trends', 'url': reverse('analytics:crime_trends')},
            {'label': 'Open the crime map', 'url': _map_url()},
        ],
        'intent': 'trend',
    }


def _case_answer(case_number: str, user):
    case = scoped_cases(user).select_related(
        'category', 'district', 'region', 'station'
    ).filter(case_number__iexact=case_number).first()
    if not case:
        return {
            'reply': (
                f'I could not find case {case_number} in the records you can access. '
                'Check the reference number, or search the case list.'
            ),
            'suggestions': ['Show recent cases', 'How many cases are open?', 'Show help'],
            'actions': [{'label': 'Search all cases', 'url': reverse('crimes:case_list')}],
            'intent': 'case-lookup',
        }

    prediction = CasePrediction.objects.filter(case=case).select_related(
        'predicted_category'
    ).order_by('-created_at', '-pk').first()
    lines = [
        f'Case {case.case_number}',
        f'Offence: {case.category.name if case.category_id else "Unclassified"}',
        f'Status: {case.get_status_display()}',
        f'Station: {case.station.name if case.station_id else "Not recorded"}',
        f'District: {case.district.name if case.district_id else "Not recorded"} '
        f'({case.region.name if case.region_id else "region not recorded"})',
        f'Reported: {case.date_reported:%d %b %Y} · Occurred: {case.date_occurred:%d %b %Y}',
        f'Victim: {case.victim_name or "not recorded"}',
        f'Suspect: {case.suspect_name or "not recorded"}'
        + (' · in custody' if case.suspect_arrested else ''),
    ]
    if case.latitude is not None and case.longitude is not None:
        lines.append(f'Coordinates: {case.latitude:.5f}, {case.longitude:.5f}')
    if prediction and prediction.predicted_category_id:
        lines.append(
            f'Offence assessment: {prediction.predicted_category.name} '
            f'({prediction.confidence * 100:.0f}% confidence)'
        )
    if case.narrative:
        excerpt = case.narrative.strip()
        if len(excerpt) > 260:
            excerpt = excerpt[:257].rstrip() + '…'
        lines.extend(['', excerpt])
    lines.extend(['', _scope_note(user)])
    return {
        'reply': '\n'.join(lines),
        'suggestions': ['Where is this on the map?', 'Show recent cases', 'Show help'],
        'actions': [
            {'label': 'Open the case file', 'url': reverse('crimes:case_detail', args=[case.pk])},
            {'label': 'Open on the crime map', 'url': _map_url(district=case.district_id)},
        ],
        'intent': 'case-lookup',
    }


def _help_answer(user):
    actions = [
        {'label': 'Open the crime map', 'url': reverse('crimes:crime_map')},
        {'label': 'View cases', 'url': reverse('crimes:case_list')},
        {'label': 'Generate a report', 'url': reverse('reports:index')},
    ]
    if can_view_intelligence(user):
        actions.append({'label': 'Intelligence overview', 'url': reverse('intelligence:overview')})

    reply = (
        'I am the UPCDAS assistant. I answer questions from the crime records you are '
        f'allowed to see ({_scope_label(user)}).\n\n'
        'Try asking me:\n'
        '• How many cases are open?\n'
        '• Show robbery cases in Kampala.\n'
        '• Where are the current hotspots?\n'
        '• What patrol windows are planned?\n'
        '• Tell me about case UPF-2024-ABC123.\n'
        '• What is the monthly trend?\n'
        '• How do I add a case or export a report?\n\n'
        'For the map, use the filters and layer buttons on the Crime Map page. '
        'The assistant can also open the map with filters already applied.'
    )
    return {
        'reply': reply,
        'suggestions': DEFAULT_SUGGESTIONS,
        'actions': actions,
        'intent': 'help',
    }


def _how_to_answer(text: str, user):
    lowered = text.lower()
    if 'password' in lowered:
        return {
            'reply': (
                'To change your password, open your profile menu at the top-right of the '
                'screen and choose Change Password. You will need your current password.'
            ),
            'suggestions': ['Show help', 'How do I export a report?'],
            'actions': [
                {'label': 'Change password', 'url': reverse('accounts:password_change')},
                {'label': 'My profile', 'url': reverse('accounts:profile')},
            ],
            'intent': 'how-to',
        }
    if 'add' in lowered and ('case' in lowered or 'crime' in lowered or 'report' in lowered):
        if user.can_enter_crime:
            return {
                'reply': (
                    'To add a new crime case, choose New Case in the sidebar. Select the station, '
                    'district and offence, then record the dates, victim and suspect details. '
                    'If you have the scene coordinates, enter them so the case appears on the map. '
                    'Save the case to generate its reference number.'
                ),
                'suggestions': ['Open the crime map', 'Show recent cases', 'Show help'],
                'actions': [
                    {'label': 'Add a new case', 'url': reverse('crimes:case_create')},
                    {'label': 'View cases', 'url': reverse('crimes:case_list')},
                ],
                'intent': 'how-to',
            }
        return {
            'reply': (
                'Your role does not allow you to create cases. Ask a station registrar or '
                'administrator to record the case, or contact your supervisor to update your access.'
            ),
            'suggestions': ['Show help', 'Show recent cases'],
            'actions': [{'label': 'View cases', 'url': reverse('crimes:case_list')}],
            'intent': 'how-to',
        }
    if 'export' in lowered or 'report' in lowered or 'pdf' in lowered or 'excel' in lowered:
        return {
            'reply': (
                'Open Generate Reports to produce PDF or Excel summaries. Most charts also have '
                'CSV and PDF buttons in their top-right corner. The crime map has an Export CSV '
                'button that downloads the cases currently shown by your filters.'
            ),
            'suggestions': ['Show help', 'Open the crime map'],
            'actions': [
                {'label': 'Generate reports', 'url': reverse('reports:index')},
                {'label': 'Monthly summary', 'url': reverse('reports:monthly_summary')},
            ],
            'intent': 'how-to',
        }
    if 'map' in lowered:
        return {
            'reply': (
                'The Crime Map lets you filter by region, district, offence, status and date, '
                'search for a case, and switch between incident markers, a heatmap, district '
                'bubbles, police stations and intelligence predictions. Use Fit selection to '
                'zoom to the current results, My location to find yourself, and Export CSV to '
                'download the filtered cases.'
            ),
            'suggestions': ['Where are the current hotspots?', 'Show help'],
            'actions': [{'label': 'Open the crime map', 'url': reverse('crimes:crime_map')}],
            'intent': 'how-to',
        }
    return None


def answer(question: str, user) -> dict:
    """Return a JSON-serialisable answer for the signed-in officer."""
    if not user or not user.is_authenticated:
        return {
            'reply': 'Please sign in to use the assistant.',
            'suggestions': [],
            'actions': [],
            'intent': 'unauthenticated',
        }

    text = (question or '').strip()
    if not text:
        return _help_answer(user)

    text = text[:MAX_QUESTION_LENGTH]

    if GREETING_RE.match(text):
        return {
            'reply': (
                f'Hello {user.get_full_name() or user.username}. I can help you understand '
                f'the crime records for {_scope_label(user)}, find hotspots, check patrol '
                'plans or explain how to use the system. What would you like to know?'
            ),
            'suggestions': DEFAULT_SUGGESTIONS,
            'actions': [{'label': 'Open the crime map', 'url': _map_url()}],
            'intent': 'greeting',
        }

    if THANKS_RE.search(text) and len(text) < 40:
        return {
            'reply': 'You are welcome. Ask me again whenever you need a figure or a pointer.',
            'suggestions': DEFAULT_SUGGESTIONS,
            'actions': [],
            'intent': 'thanks',
        }

    case_match = CASE_NUMBER_RE.search(text)
    if case_match:
        return _case_answer(case_match.group(0).upper(), user)

    lowered = text.lower()

    # Specific guidance before generic help so "how do I add a case" gets steps.
    if any(phrase in lowered for phrase in ('how do i', 'how to', 'where do i')):
        how_to = _how_to_answer(text, user)
        if how_to:
            return how_to

    if any(phrase in lowered for phrase in (
        'help', 'what can you do', 'what do you do', 'guide', 'instructions',
        'show me around', 'assist me', 'support',
    )):
        return _help_answer(user)

    if any(word in lowered for word in ('patrol', 'deployment', 'shift plan')):
        return _patrol_answer(user)

    if any(word in lowered for word in ('alert', 'notification', 'urgent queue')):
        return _alert_answer(user)

    if any(word in lowered for word in (
        'offender', 'repeat offender', 'wanted person', 'criminal record',
    )):
        return _offender_answer(user)

    # Resolve named filters before generic counting.
    districts = list(scoped_cases(user).values('district__id', 'district__name').distinct())
    from core.models import District

    visible_district_ids = [row['district__id'] for row in districts]
    district = _named_match(
        text, District.objects.filter(pk__in=visible_district_ids)
    )
    region = _named_match(text, scoped_regions(user))
    category = _named_match(text, CrimeCategory.objects.filter(is_active=True))
    status = _status_match(text)
    start, end, period_label = _period_match(text)
    text_query = ''
    if not district and not region and not category and not status and not period_label:
        if len(text) <= 40 and not any(word in lowered for word in (
            'how many', 'count', 'total', 'show', 'list', 'what', 'which', 'where',
            'recent', 'latest', 'trend', 'summary', 'statistics', 'stats', 'overview',
        )):
            text_query = text

    filtered = scoped_cases(user)
    if district:
        filtered = filtered.filter(district=district)
    if region:
        filtered = filtered.filter(region=region)
    if category:
        filtered = filtered.filter(category=category)
    if status:
        filtered = filtered.filter(status=status)
    if start and end:
        filtered = _apply_period(filtered, start, end)
    if text_query:
        filtered = filtered.filter(
            Q(case_number__icontains=text_query)
            | Q(victim_name__icontains=text_query)
            | Q(suspect_name__icontains=text_query)
            | Q(village__icontains=text_query)
            | Q(sub_county__icontains=text_query)
        )

    has_filter = any((district, region, category, status, period_label, text_query))

    if any(word in lowered for word in (
        'map', 'hotspot', 'hot spot', 'where are', 'where is', 'location', 'mapped',
        'geographic', 'district with the most',
    )):
        return _map_answer(user, district=district, region=region, category=category)

    if has_filter:
        description = _filter_description(
            district, region, category, status, period_label, text_query
        )
        return _filtered_answer(
            filtered, description, user, district=district, region=region,
            category=category, status=status,
        )

    if any(word in lowered for word in ('trend', 'monthly', 'month by month', 'over time',
                                        'increase', 'decrease')):
        return _trend_answer(user)

    if any(word in lowered for word in ('recent', 'latest', 'newest', 'last case')):
        return _recent_answer(user)

    if any(word in lowered for word in ('arrest', 'convict')):
        cases = scoped_cases(user)
        arrested = cases.filter(suspect_arrested=True).count()
        convicted = cases.filter(convicted=True).count()
        total = cases.count()
        return {
            'reply': (
                f'For {_scope_label(user)}: {arrested} of {total} cases have an arrested '
                f'suspect, and {convicted} cases have a recorded conviction.\n\n'
                f'{_scope_note(user)}'
            ),
            'suggestions': ['How many cases are open?', 'Show recent cases', 'Show help'],
            'actions': [{'label': 'View cases', 'url': reverse('crimes:case_list')}],
            'intent': 'arrests',
        }

    if any(word in lowered for word in ('gps', 'coordinate', 'mapped', 'unmapped')):
        cases = scoped_cases(user)
        total = cases.count()
        mapped = cases.filter(latitude__isnull=False, longitude__isnull=False).count()
        missing = total - mapped
        return {
            'reply': (
                f'{mapped} of {total} cases for {_scope_label(user)} have map coordinates. '
                f'{missing} cases cannot appear on the map until coordinates are added.\n\n'
                'You can add coordinates when editing a case, or ask a registrar to update it.'
            ),
            'suggestions': ['Open the crime map', 'Show recent cases', 'Show help'],
            'actions': [{'label': 'Open the crime map', 'url': _map_url()}],
            'intent': 'gps-coverage',
        }

    if any(word in lowered for word in ('how many', 'count', 'total', 'number of',
                                        'statistics', 'stats', 'summary', 'overview',
                                        'breakdown', 'all cases', 'case list')):
        return _overview_answer(scoped_cases(user), user)

    # Friendly fallback that still offers useful next steps.
    return {
        'reply': (
            f'I did not quite understand “{text}”. I can answer questions about case counts, '
            'status, districts, offence types, hotspots, patrol plans, alerts, repeat offenders '
            f'and individual case references for {_scope_label(user)}.\n\n'
            'Try: “How many robbery cases are open in Kampala?” or “Show the hotspots.”'
        ),
        'suggestions': DEFAULT_SUGGESTIONS,
        'actions': [
            {'label': 'Open the crime map', 'url': _map_url()},
            {'label': 'Show help', 'url': reverse('crimes:crime_map')},
        ],
        'intent': 'fallback',
    }
