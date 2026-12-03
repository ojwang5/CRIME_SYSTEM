"""Repeat-offender risk using suspect history, arrests and bail position."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from ai_engine.ml.features import SEVERITY_WEIGHT, WEAPON_WEIGHT
from ai_engine.ml.registry import load_active, save_bundle

MODEL_NAME = 'repeat_offender'
RANDOM_STATE = 43
FEATURES = [
    'case_count', 'arrest_count', 'prior_convictions', 'bail_granted',
    'bail_denied', 'bail_bond', 'avg_severity', 'weapon_weight',
    'night_share', 'days_since_last', 'district_density', 'age', 'male',
]
FEATURE_LABELS = {
    'case_count': 'Number of linked cases',
    'arrest_count': 'Previous arrests',
    'prior_convictions': 'Prior convictions',
    'bail_granted': 'Bail granted before',
    'bail_denied': 'Bail denied before',
    'bail_bond': 'Released on police bond',
    'avg_severity': 'Average offence severity',
    'weapon_weight': 'Weapon involvement',
    'night_share': 'Night-time activity',
    'days_since_last': 'Days since last case',
    'district_density': 'District case density',
    'age': 'Suspect age',
    'male': 'Male suspect',
}
UNKNOWN_NAMES = {'', 'unknown', 'unknown male', 'unknown female', 'unidentified'}


def _bail_for(case) -> str:
    if case.convicted:
        return 'denied'
    if case.status == 'court':
        return 'granted'
    if case.suspect_arrested:
        return 'bond'
    return 'not_granted'


def _normalise(name: str) -> str:
    return ' '.join((name or '').strip().lower().split())


def build_profiles(cases) -> list[dict]:
    grouped = defaultdict(list)
    for case in cases:
        key = _normalise(case.suspect_name)
        if key in UNKNOWN_NAMES:
            continue
        grouped[key].append(case)

    if not grouped:
        return []

    district_counts = Counter(case.district_id for case in cases)
    max_density = max(district_counts.values()) or 1
    today = date.today()

    profiles = []
    for key, group in grouped.items():
        group.sort(key=lambda case: case.date_occurred or case.date_reported)
        latest = group[-1]
        incident_date = latest.date_occurred or latest.date_reported
        bail_counts = Counter(_bail_for(case) for case in group)
        bail_status = bail_counts.most_common(1)[0][0]
        arrests = sum(1 for case in group if case.suspect_arrested)
        convictions = sum(1 for case in group if case.convicted)
        severities = [
            SEVERITY_WEIGHT.get(case.category.severity, 0.5)
            for case in group if case.category_id
        ]
        weapons = [WEAPON_WEIGHT.get(case.weapon_type, 0.0) for case in group]
        night = sum(1 for case in group if case.time_of_day == 'night') / len(group)
        age = next((case.suspect_age for case in reversed(group) if case.suspect_age), None)
        gender = next((case.suspect_gender for case in reversed(group)
                       if case.suspect_gender and case.suspect_gender != 'unknown'), 'unknown')

        features = {
            'case_count': len(group),
            'arrest_count': arrests,
            'prior_convictions': convictions,
            'bail_granted': int(bail_status == 'granted'),
            'bail_denied': int(bail_status == 'denied'),
            'bail_bond': int(bail_status == 'bond'),
            'avg_severity': float(np.mean(severities)) if severities else 0.5,
            'weapon_weight': float(np.mean(weapons)) if weapons else 0.0,
            'night_share': float(night),
            'days_since_last': max(0, (today - incident_date).days),
            'district_density': district_counts.get(latest.district_id, 0) / max_density,
            'age': int(age or 30),
            'male': int(gender == 'male'),
        }
        profiles.append({
            'name': latest.suspect_name.strip(),
            'key': key,
            'district_id': latest.district_id,
            'district': latest.district.name if latest.district_id else '',
            'gender': gender,
            'age': age,
            'bail_status': bail_status,
            'arrest_count': arrests,
            'prior_convictions': convictions,
            'last_arrest_date': incident_date,
            'cases': [case.pk for case in group],
            'features': features,
            'repeat': int(len(group) >= 2),
            'top_category': Counter(
                case.category.name for case in group if case.category_id
            ).most_common(1)[0][0],
        })
    return profiles


def _matrix(profiles):
    return np.array([[profile['features'][name] for name in FEATURES] for profile in profiles], dtype=float)


def train(cases) -> dict:
    profiles = build_profiles(cases)
    if len(profiles) < 20:
        raise ValueError('At least 20 identified suspects are needed to train this model.')

    X = _matrix(profiles)
    y = np.array([profile['repeat'] for profile in profiles])
    if len(set(y)) < 2:
        raise ValueError('Repeat and first-time suspects are both required.')

    stratify = y if min(Counter(y).values()) >= 2 else None
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=RANDOM_STATE, stratify=stratify,
    )
    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)

    model = LogisticRegression(
        max_iter=1200, class_weight='balanced', C=0.9, random_state=RANDOM_STATE,
    )
    model.fit(X_train_scaled, y_train)
    probabilities = model.predict_proba(X_test_scaled)[:, 1]
    predictions = (probabilities >= 0.5).astype(int)

    metrics = {
        'suspects': len(profiles),
        'repeat_suspects': int(y.sum()),
        'accuracy': float(accuracy_score(y_test, predictions)),
        'precision': float(precision_score(y_test, predictions, zero_division=0)),
        'recall': float(recall_score(y_test, predictions, zero_division=0)),
        'roc_auc': float(roc_auc_score(y_test, probabilities)) if len(set(y_test)) > 1 else None,
    }
    bundle = {
        'kind': 'repeat_offender',
        'model': model,
        'scaler': scaler,
        'features': FEATURES,
        'metrics': metrics,
    }
    record = save_bundle(MODEL_NAME, bundle, metrics)
    bundle['model_id'] = record.pk
    bundle['version'] = record.version
    bundle['profiles'] = profiles
    return bundle


def score_profile(bundle: dict, profile: dict) -> dict:
    values = np.array([[profile['features'][name] for name in FEATURES]], dtype=float)
    scaled = bundle['scaler'].transform(values)
    probability = float(bundle['model'].predict_proba(scaled)[0, 1])
    coefficients = bundle['model'].coef_[0]
    contributions = coefficients * scaled[0]
    order = np.argsort(np.abs(contributions))[::-1]

    factors = []
    for index in order[:5]:
        feature = FEATURES[index]
        factors.append({
            'feature': feature,
            'label': FEATURE_LABELS[feature],
            'value': profile['features'][feature],
            'contribution': round(float(contributions[index]), 4),
        })

    if probability >= 0.8:
        level = 'critical'
    elif probability >= 0.62:
        level = 'high'
    elif probability >= 0.42:
        level = 'medium'
    else:
        level = 'low'
    return {
        'probability': round(probability, 4),
        'level': level,
        'factors': factors,
    }


def active_bundle():
    return load_active(MODEL_NAME)
