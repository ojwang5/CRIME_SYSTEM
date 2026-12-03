"""Shared feature preparation for the intelligence models.

Everything the models see is derived from fields an officer already records,
so a prediction can always be traced back to a real case detail.
"""
from __future__ import annotations

from datetime import date, datetime, time

import numpy as np
import pandas as pd
from sklearn.preprocessing import OrdinalEncoder

TIME_BAND_HOURS = {
    'night': 22,
    'morning': 9,
    'afternoon': 14,
    'evening': 18,
}

TIME_BAND_LABELS = {
    'night': 'night (20:00–05:59)',
    'morning': 'morning (06:00–11:59)',
    'afternoon': 'afternoon (12:00–16:59)',
    'evening': 'evening (17:00–19:59)',
}

CATEGORICAL_FEATURES = [
    'district',
    'region',
    'time_band',
    'mo_family',
    'weapon',
    'victim_gender',
    'suspect_gender',
    'month',
    'day_of_week',
]

NUMERIC_FEATURES = [
    'hour',
    'victim_age',
    'suspect_age',
    'arrested',
    'has_suspect',
    'property_value_log',
    'is_weekend',
]

FEATURE_NAMES = CATEGORICAL_FEATURES + NUMERIC_FEATURES

PRETTY_NAMES = {
    'district': 'District',
    'region': 'Region',
    'time_band': 'Time of day',
    'mo_family': 'Modus operandi',
    'weapon': 'Weapon used',
    'victim_gender': 'Victim gender',
    'suspect_gender': 'Suspect gender',
    'month': 'Month',
    'day_of_week': 'Day of week',
    'hour': 'Hour of incident',
    'victim_age': 'Victim age',
    'suspect_age': 'Suspect age',
    'arrested': 'Suspect arrested',
    'has_suspect': 'Suspect identified',
    'property_value_log': 'Property value',
    'is_weekend': 'Weekend incident',
}

DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
MONTH_NAMES = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
]

SEVERITY_WEIGHT = {'low': 0.25, 'medium': 0.5, 'high': 0.75, 'critical': 1.0}
WEAPON_WEIGHT = {'none': 0.0, 'other': 0.2, 'blunt': 0.4, 'blade': 0.6,
                 'firearm': 0.9, 'explosive': 1.0}


def band_for_hour(hour: int) -> str:
    if hour >= 20 or hour <= 5:
        return 'night'
    if hour <= 11:
        return 'morning'
    if hour <= 16:
        return 'afternoon'
    return 'evening'


def band_from_text(value: str, fallback_hour: int = 12) -> str:
    if value in TIME_BAND_LABELS:
        return value
    return band_for_hour(fallback_hour)


def _incident_date(case) -> date:
    return case.date_occurred or case.date_reported


def _incident_hour(case) -> int:
    if case.time_occurred:
        return case.time_occurred.hour
    return TIME_BAND_HOURS.get(case.time_of_day, 12)


def _safe_age(value, fallback: int = 30) -> int:
    if value is None:
        return fallback
    return max(0, min(int(value), 100))


MO_KEYWORDS = [
    ('armed', ['gunpoint', 'firearm', 'armed', 'pistol', 'rifle', 'gun']),
    ('forced entry', ['forced door', 'roof entry', 'broke', 'break-in', 'iron bar', 'window used']),
    ('stealth', ['unlocked', 'snatched', 'lifted', 'sneaked', 'stolen from', 'without keys']),
    ('deception', ['fake', 'forged', 'bribe', 'fraud', 'false promise', 'con ', 'impersonat']),
    ('cyber', ['mobile money', ' sim ', 'pin', 'social media', 'fake link', 'online']),
    ('domestic', ['quarrel', 'domestic', 'spouse', 'household', 'guardian', 'relative']),
    ('violent', ['assault', 'attack', 'beat', 'struck', 'blow', 'knife', 'threat']),
    ('traffic', ['vehicle', 'motorcycle', 'boda', 'road', 'knocked', 'driver', 'parking']),
]


def mo_family(text: str) -> str:
    text = f' {text.lower()} '
    for family, keywords in MO_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return family
    return 'other'


def _property_value(case) -> float:
    try:
        value = float(case.property_value or 0)
    except (TypeError, ValueError):
        value = 0.0
    return float(np.log1p(max(value, 0)))


def case_row(case) -> dict:
    incident = _incident_date(case)
    hour = _incident_hour(case)
    description = ' '.join(filter(None, [
        case.narrative or '',
        case.suspect_description or '',
        case.offence.name if case.offence_id else '',
        case.weapon_type or '',
    ]))
    return {
        'case_id': case.pk,
        'district': case.district.name if case.district_id else 'Unknown',
        'region': case.region.name if case.region_id else 'Unknown',
        'time_band': band_from_text(case.time_of_day, hour),
        'mo_family': mo_family(description),
        'weapon': case.weapon_type or 'none',
        'victim_gender': case.victim_gender or 'unknown',
        'suspect_gender': case.suspect_gender or 'unknown',
        'month': incident.month,
        'day_of_week': incident.weekday(),
        'hour': hour,
        'victim_age': _safe_age(case.victim_age),
        'suspect_age': _safe_age(case.suspect_age),
        'arrested': int(bool(case.suspect_arrested)),
        'has_suspect': int(bool((case.suspect_name or '').strip()
                                and 'unknown' not in (case.suspect_name or '').lower())),
        'property_value_log': _property_value(case),
        'is_weekend': int(incident.weekday() >= 5),
        'severity': case.category.severity if case.category_id else 'medium',
        'category': case.category.name if case.category_id else 'Unknown',
        'category_id': case.category_id,
        'date': incident,
        'year': incident.year,
        'latitude': case.latitude,
        'longitude': case.longitude,
        'suspect_name': case.suspect_name or '',
        'description': description,
    }


def build_frame(cases) -> pd.DataFrame:
    rows = [case_row(case) for case in cases]
    return pd.DataFrame(rows)


class FeatureEncoder:
    """Encodes categorical columns once so training and scoring agree."""

    def __init__(self):
        self.encoder = OrdinalEncoder(
            handle_unknown='use_encoded_value', unknown_value=-1, dtype=np.float64,
        )
        self.fitted = False

    def fit(self, frame: pd.DataFrame) -> 'FeatureEncoder':
        self.encoder.fit(frame[CATEGORICAL_FEATURES])
        self.fitted = True
        return self

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        categories = self.encoder.transform(frame[CATEGORICAL_FEATURES])
        numeric = frame[NUMERIC_FEATURES].astype(float).to_numpy()
        return np.hstack([categories, numeric])

    def fit_transform(self, frame: pd.DataFrame) -> np.ndarray:
        return self.fit(frame).transform(frame)


def encode_target(labels):
    values, index = np.unique(np.asarray(labels, dtype=object), return_inverse=True)
    return index.astype(np.int64), list(values)


def pretty_feature(name: str) -> str:
    return PRETTY_NAMES.get(name, name.replace('_', ' ').title())


def describe_value(feature: str, value) -> str:
    if feature == 'time_band':
        return TIME_BAND_LABELS.get(str(value), str(value))
    if feature == 'day_of_week':
        try:
            return DAY_NAMES[int(value)]
        except (TypeError, ValueError):
            return str(value)
    if feature == 'month':
        try:
            return MONTH_NAMES[int(value) - 1]
        except (TypeError, ValueError, IndexError):
            return str(value)
    if feature in ('arrested', 'has_suspect', 'is_weekend'):
        return 'Yes' if int(value) == 1 else 'No'
    if feature == 'hour':
        return f'{int(value):02d}:00'
    if isinstance(value, float):
        return f'{value:.2f}'
    return str(value)
