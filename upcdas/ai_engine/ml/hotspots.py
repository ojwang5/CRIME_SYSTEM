"""Grid-based hotspot scoring with random forest and XGBoost regressors."""
from __future__ import annotations

from collections import Counter
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

from ai_engine.ml.features import DAY_NAMES, SEVERITY_WEIGHT, build_frame
from ai_engine.ml.registry import load_active, save_bundle

MODEL_NAME = 'hotspot_regressor'
RANDOM_STATE = 23
HOTSPOT_FEATURES = [
    'history_count', 'history_severity', 'night_share', 'weapon_share',
    'arrest_rate', 'category_spread', 'district_avg', 'latitude', 'longitude',
    'month',
]


def _cell(lat: float, lon: float, size: float) -> tuple[float, float]:
    return (round(lat / size) * size, round(lon / size) * size)


def _build_cells(frame: pd.DataFrame, size: float, as_of: pd.Timestamp):
    recent_start = as_of - pd.Timedelta(days=90)
    history_start = recent_start - pd.Timedelta(days=180)
    frame = frame.copy()
    frame['when'] = pd.to_datetime(frame['date'])
    frame['cell'] = [
        _cell(lat, lon, size) for lat, lon in zip(frame['latitude'], frame['longitude'])
    ]
    frame['severity_weight'] = frame['severity'].map(SEVERITY_WEIGHT).fillna(0.5)
    frame['weapon_weight'] = frame['weapon'].map(
        {'none': 0, 'other': 0.2, 'blunt': 0.4, 'blade': 0.6, 'firearm': 0.9, 'explosive': 1.0}
    ).fillna(0)

    cells = []
    for (lat, lon), group in frame.groupby('cell'):
        history = group[(group['when'] >= history_start) & (group['when'] < recent_start)]
        recent = group[group['when'] >= recent_start]
        if len(history) == 0:
            continue
        night_share = (history['time_band'] == 'night').mean()
        weapon_share = history['weapon_weight'].mean()
        arrest_rate = history['arrested'].mean()
        severity = history['severity_weight'].mean()
        category_spread = history['category'].nunique()
        district_avg = len(history) / max(history['district'].nunique(), 1)
        cells.append({
            'latitude': round(lat, 5),
            'longitude': round(lon, 5),
            'district': history['district'].mode().iat[0],
            'region': history['region'].mode().iat[0],
            'history_count': int(len(history)),
            'history_severity': float(severity),
            'night_share': float(night_share),
            'weapon_share': float(weapon_share),
            'arrest_rate': float(arrest_rate),
            'category_spread': int(category_spread),
            'district_avg': float(district_avg),
            'month': int(as_of.month),
            'recent_count': int(len(recent)),
            'top_category': recent['category'].mode().iat[0] if len(recent) else history['category'].mode().iat[0],
            'recent_night_share': float((recent['time_band'] == 'night').mean()) if len(recent) else 0,
            'recent_weapon': recent['weapon'].mode().iat[0] if len(recent) else history['weapon'].mode().iat[0],
        })
    return pd.DataFrame(cells), recent_start, history_start


def _patrol_window(frame: pd.DataFrame, lat: float, lon: float, size: float) -> str:
    nearby = frame[
        (frame['latitude'].sub(lat).abs() <= size * 1.2)
        & (frame['longitude'].sub(lon).abs() <= size * 1.2)
    ]
    if nearby.empty:
        return 'No clear window'
    days = nearby['day_of_week'].astype(int)
    hours = nearby['hour'].astype(int)
    day = int(days.mode().iat[0])
    peak = int(hours.mode().iat[0])
    start = max(0, peak - 2)
    return f'{DAY_NAMES[day]} {start:02d}:00–{min(23, peak + 2):02d}:59'


def _risk_level(score: int) -> str:
    if score >= 80:
        return 'critical'
    if score >= 62:
        return 'high'
    if score >= 40:
        return 'medium'
    return 'low'


def train(cases, cell_size: float = 0.09, top_n: int = 28, min_cases: int = 3) -> dict:
    frame = build_frame(cases)
    frame = frame[frame['latitude'].notna() & frame['longitude'].notna()].copy()
    if len(frame) < 80:
        raise ValueError('At least 80 geocoded cases are needed to build hotspots.')

    as_of = pd.to_datetime(frame['date']).max().normalize()
    cells, recent_start, history_start = _build_cells(frame, cell_size, as_of)
    cells = cells[cells['history_count'] >= 2].copy()
    if len(cells) < 25:
        raise ValueError('Not enough grid cells with history. Add more geocoded cases.')

    X = cells[HOTSPOT_FEATURES].astype(float)
    y = cells['recent_count'].astype(float)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=RANDOM_STATE,
    )

    forest = RandomForestRegressor(
        n_estimators=260, max_depth=12, min_samples_leaf=2,
        random_state=RANDOM_STATE, n_jobs=1,
    )
    forest.fit(X_train, y_train)

    boost = None
    try:
        from xgboost import XGBRegressor

        boost = XGBRegressor(
            n_estimators=220, max_depth=4, learning_rate=0.07,
            subsample=0.9, colsample_bytree=0.9, reg_lambda=1.5,
            objective='reg:squarederror', tree_method='hist',
            random_state=RANDOM_STATE, n_jobs=1, verbosity=0,
        )
        boost.fit(X_train, y_train)
    except Exception:
        boost = None

    forest_test = forest.predict(X_test)
    boost_test = boost.predict(X_test) if boost is not None else None
    combined_test = (0.55 * forest_test + 0.45 * boost_test) if boost_test is not None else forest_test

    metrics = {
        'cells': int(len(cells)),
        'cell_size_degrees': cell_size,
        'history_start': history_start.date().isoformat(),
        'recent_start': recent_start.date().isoformat(),
        'as_of': as_of.date().isoformat(),
        'mae': float(mean_absolute_error(y_test, combined_test)),
        'r2': float(r2_score(y_test, combined_test)) if len(y_test) > 1 else 0.0,
        'forest_mae': float(mean_absolute_error(y_test, forest_test)),
        'xgboost_mae': float(mean_absolute_error(y_test, boost_test)) if boost_test is not None else None,
    }

    bundle = {
        'kind': 'hotspot',
        'forest': forest,
        'boost': boost,
        'feature_names': HOTSPOT_FEATURES,
        'metrics': metrics,
        'cell_size': cell_size,
        'as_of': as_of.date().isoformat(),
    }
    record = save_bundle(MODEL_NAME, bundle, metrics)
    bundle['model_id'] = record.pk
    bundle['version'] = record.version

    # Score the most recent history window to describe the coming 90 days.
    live = cells.copy()
    live['predicted'] = forest.predict(live[HOTSPOT_FEATURES].astype(float))
    if boost is not None:
        live['predicted'] = 0.55 * live['predicted'] + 0.45 * boost.predict(
            live[HOTSPOT_FEATURES].astype(float)
        )
    live['predicted'] = live['predicted'].clip(lower=0)

    # Risk blends expected volume with the severity of what normally happens there.
    raw = live['predicted'] * (0.65 + 0.7 * live['history_severity'])
    ranks = raw.rank(pct=True) * 100
    live['risk_score'] = ranks.round().astype(int).clip(0, 100)
    live = live[live['history_count'] >= min_cases]
    live = live.sort_values(['risk_score', 'predicted'], ascending=False).head(top_n)

    results = []
    for _, row in live.iterrows():
        window = _patrol_window(
            frame, float(row['latitude']), float(row['longitude']), cell_size,
        )
        support = min(1.0, row['history_count'] / 12)
        agreement = 1.0
        if boost is not None:
            single = pd.DataFrame([row[HOTSPOT_FEATURES].astype(float)])
            f_pred = float(forest.predict(single)[0])
            b_pred = float(boost.predict(single)[0])
            agreement = 1 - abs(f_pred - b_pred) / max(f_pred + b_pred, 1)
        confidence = round((0.45 * support + 0.55 * agreement) * 100, 1)
        importance = forest.feature_importances_
        drivers = sorted(
            [
                {
                    'feature': name,
                    'label': name.replace('_', ' ').title(),
                    'weight': float(importance[i]),
                }
                for i, name in enumerate(HOTSPOT_FEATURES)
            ],
            key=lambda item: item['weight'],
            reverse=True,
        )[:4]
        if row['night_share'] > 0.45:
            drivers.insert(0, {'feature': 'night_share', 'label': 'Night-time concentration',
                               'weight': round(float(row['night_share']), 2)})
        results.append({
            'latitude': float(row['latitude']),
            'longitude': float(row['longitude']),
            'district': row['district'],
            'region': row['region'],
            'predicted_count': round(float(row['predicted']), 1),
            'risk_score': int(row['risk_score']),
            'risk_level': _risk_level(int(row['risk_score'])),
            'confidence': confidence,
            'predicted_category': row['top_category'],
            'patrol_window': window,
            'top_factors': drivers,
            'trend': 'rising' if row['recent_count'] > row['history_count'] / 2 else 'steady',
            'history_count': int(row['history_count']),
            'recent_count': int(row['recent_count']),
        })

    return {'bundle': bundle, 'hotspots': results, 'metrics': metrics}


def active_bundle():
    return load_active(MODEL_NAME)
