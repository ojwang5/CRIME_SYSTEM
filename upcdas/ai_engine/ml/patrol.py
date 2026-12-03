"""Patrol timing: when a district is most likely to record its next offences.

The day model deliberately does not see the incident's own day of week; it
learns the pattern from district, offence, region and month. The time model
then uses the predicted day to estimate the peak band and hour. This keeps the
patrol advice honest instead of simply replaying the day column back.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, mean_absolute_error
from sklearn.model_selection import train_test_split
from sklearn.neighbors import KNeighborsRegressor
from sklearn.preprocessing import OrdinalEncoder
from sklearn.tree import DecisionTreeClassifier

from ai_engine.ml.features import (
    DAY_NAMES,
    TIME_BAND_LABELS,
    build_frame,
)
from ai_engine.ml.registry import load_active, save_bundle

MODEL_NAME = 'patrol_timing'
RANDOM_STATE = 29

DAY_CATEGORICAL = ['district', 'region', 'category']
DAY_NUMERIC = ['month']
TIME_CATEGORICAL = ['district', 'region', 'category']
TIME_NUMERIC = ['month', 'day_of_week']


class PatrolEncoder:
    """Small ordinal encoder for the two patrol feature sets."""

    def __init__(self, categorical, numeric):
        self.categorical = categorical
        self.numeric = numeric
        self.encoder = OrdinalEncoder(
            handle_unknown='use_encoded_value', unknown_value=-1, dtype=np.float64,
        )

    def fit(self, frame: pd.DataFrame):
        self.encoder.fit(frame[self.categorical])
        return self

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        categories = self.encoder.transform(frame[self.categorical])
        numeric = frame[self.numeric].astype(float).to_numpy()
        return np.hstack([categories, numeric])

    def fit_transform(self, frame: pd.DataFrame) -> np.ndarray:
        return self.fit(frame).transform(frame)


def _training_frame(cases) -> pd.DataFrame:
    frame = build_frame(cases)
    return frame[frame['category'].notna()].copy()


def train(cases) -> dict:
    frame = _training_frame(cases)
    if len(frame) < 80:
        raise ValueError('At least 80 cases are needed to train patrol timing.')

    day_encoder = PatrolEncoder(DAY_CATEGORICAL, DAY_NUMERIC)
    time_encoder = PatrolEncoder(TIME_CATEGORICAL, TIME_NUMERIC)
    X_day = day_encoder.fit_transform(frame)
    X_time = time_encoder.fit_transform(frame)

    y_day = frame['day_of_week'].astype(int).to_numpy()
    y_band = frame['time_band'].astype(str).to_numpy()
    y_hour = frame['hour'].astype(float).to_numpy()

    (
        day_X_train, day_X_test,
        time_X_train, time_X_test,
        day_train, day_test,
        band_train, band_test,
        hour_train, hour_test,
    ) = train_test_split(
        X_day, X_time, y_day, y_band, y_hour,
        test_size=0.22, random_state=RANDOM_STATE,
    )

    day_tree = DecisionTreeClassifier(
        max_depth=6, min_samples_leaf=12, random_state=RANDOM_STATE,
    )
    day_tree.fit(day_X_train, day_train)
    band_tree = DecisionTreeClassifier(
        max_depth=6, min_samples_leaf=12, random_state=RANDOM_STATE,
    )
    band_tree.fit(time_X_train, band_train)
    hour_knn = KNeighborsRegressor(n_neighbors=21, weights='distance')
    hour_knn.fit(time_X_train, hour_train)

    day_pred = day_tree.predict(day_X_test)
    band_pred = band_tree.predict(time_X_test)
    hour_pred = hour_knn.predict(time_X_test)

    metrics = {
        'samples': int(len(frame)),
        'day_accuracy': float(accuracy_score(day_test, day_pred)),
        'band_accuracy': float(accuracy_score(band_test, band_pred)),
        'hour_mae': float(mean_absolute_error(hour_test, np.clip(hour_pred, 0, 23))),
        'day_classes': [DAY_NAMES[i] for i in sorted(set(y_day))],
        'band_classes': sorted(set(y_band)),
    }
    bundle = {
        'kind': 'patrol',
        'day_encoder': day_encoder,
        'time_encoder': time_encoder,
        'day_tree': day_tree,
        'band_tree': band_tree,
        'hour_knn': hour_knn,
        'feature_names': DAY_CATEGORICAL + DAY_NUMERIC + TIME_NUMERIC,
        'metrics': metrics,
    }
    record = save_bundle(MODEL_NAME, bundle, metrics)
    bundle['model_id'] = record.pk
    bundle['version'] = record.version
    bundle['frame'] = frame
    return bundle


def build_plans(bundle: dict, cases, plans_per_district: int = 2) -> list[dict]:
    frame = bundle.get('frame')
    if frame is None:
        frame = _training_frame(cases)

    day_encoder = bundle['day_encoder']
    time_encoder = bundle['time_encoder']
    day_tree = bundle['day_tree']
    band_tree = bundle['band_tree']
    hour_knn = bundle['hour_knn']
    month = int(pd.Timestamp.today().month)

    recent_cut = pd.to_datetime(frame['date']).max() - pd.Timedelta(days=120)
    recent = frame[pd.to_datetime(frame['date']) >= recent_cut]

    plans = []
    for district, group in frame.groupby('district'):
        top_categories = group['category'].value_counts().head(plans_per_district).index
        center_lat = group['latitude'].dropna().mean()
        center_lon = group['longitude'].dropna().mean()
        region = group['region'].mode().iat[0]
        district_recent = recent[recent['district'] == district]

        for category in top_categories:
            day_row = pd.DataFrame([{
                'district': district,
                'region': region,
                'category': category,
                'month': month,
            }])
            day_proba = day_tree.predict_proba(day_encoder.transform(day_row))[0]
            day_index = int(np.argmax(day_proba))
            best_day = int(day_tree.classes_[day_index])
            day_conf = float(day_proba[day_index])

            time_row = pd.DataFrame([{
                'district': district,
                'region': region,
                'category': category,
                'month': month,
                'day_of_week': best_day,
            }])
            X_time = time_encoder.transform(time_row)
            band = str(band_tree.predict(X_time)[0])
            band_conf = float(band_tree.predict_proba(X_time).max())
            hour = int(round(float(hour_knn.predict(X_time)[0])))
            hour = max(0, min(23, hour))
            start = max(0, hour - 2)
            end = min(23, hour + 2)

            expected = int(len(group[group['category'] == category]))
            recent_count = int(len(district_recent[district_recent['category'] == category]))
            volume = min(1.0, recent_count / max(len(district_recent), 1) * 3)
            confidence = round((0.45 * day_conf + 0.35 * band_conf + 0.20 * volume) * 100, 1)

            if confidence >= 58:
                priority = 'high'
            elif confidence >= 42:
                priority = 'medium'
            else:
                priority = 'low'

            factors = [
                {'feature': 'day_of_week', 'label': 'Day of week',
                 'value': DAY_NAMES[best_day], 'contribution': round(day_conf, 3)},
                {'feature': 'time_band', 'label': 'Time band',
                 'value': TIME_BAND_LABELS.get(band, band), 'contribution': round(band_conf, 3)},
                {'feature': 'hour', 'label': 'Peak hour',
                 'value': f'{hour:02d}:00', 'contribution': round(volume, 3)},
                {'feature': 'category', 'label': 'Leading offence',
                 'value': category, 'contribution': round(volume, 3)},
            ]
            rationale = (
                f"{category} accounts for {expected} recorded cases in {district}. "
                f"The strongest pattern is {DAY_NAMES[best_day]} around {hour:02d}:00 "
                f"({TIME_BAND_LABELS.get(band, band)})."
            )
            plans.append({
                'district': district,
                'region': region,
                'day_of_week': best_day,
                'hour_start': start,
                'hour_end': end,
                'priority': priority,
                'expected_category': category,
                'confidence': confidence,
                'expected_cases': float(round(len(group[group['category'] == category]) / 12, 1)),
                'latitude': float(center_lat) if pd.notna(center_lat) else None,
                'longitude': float(center_lon) if pd.notna(center_lon) else None,
                'top_factors': factors,
                'rationale': rationale,
            })

    plans.sort(key=lambda item: (item['day_of_week'], -item['confidence']))
    return plans


def active_bundle():
    return load_active(MODEL_NAME)
