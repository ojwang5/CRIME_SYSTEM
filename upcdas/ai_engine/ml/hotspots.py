"""Grid-based hotspot scoring with random forest and XGBoost regressors.

Hotspots are scored per district grid cell and time slot so the forecast
considers where incidents happen (district/location), when in the week they
cluster (day of week), what time they peak (hour), and seasonal month patterns.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

from ai_engine.ml.features import DAY_NAMES, MONTH_NAMES, SEVERITY_WEIGHT, build_frame
from ai_engine.ml.registry import load_active, save_bundle

MODEL_NAME = 'hotspot_regressor'
RANDOM_STATE = 23
DEFAULT_CELL = 0.09

# Features used by the model. Includes district/location context and the
# temporal slot (day of week, hour, month) so predictions vary by time.
HOTSPOT_FEATURES = [
    'district_code',
    'latitude', 'longitude',
    'month', 'day_of_week', 'hour',
    'history_count', 'history_severity', 'night_share', 'weapon_share',
    'arrest_rate', 'category_spread', 'district_avg',
    'slot_history_count', 'slot_share',
]


def _cell(lat: float, lon: float, size: float) -> tuple[float, float]:
    return (round(lat / size) * size, round(lon / size) * size)


def _hour_slot(hour: int) -> int:
    # 2-hour slots keep the model stable while still giving hour-level guidance.
    hour = max(0, min(23, int(hour)))
    return (hour // 2) * 2


def _slot_label(day: int, hour: int) -> str:
    end = min(23, hour + 1)
    return f'{DAY_NAMES[int(day)]} {int(hour):02d}:00-{end:02d}:59'


def _risk_level(score: int) -> str:
    if score >= 80:
        return 'critical'
    if score >= 62:
        return 'high'
    if score >= 40:
        return 'medium'
    return 'low'


def _prepare_frame(cases) -> pd.DataFrame:
    frame = build_frame(cases)
    frame = frame[frame['latitude'].notna() & frame['longitude'].notna()].copy()
    frame['when'] = pd.to_datetime(frame['date'])
    frame['severity_weight'] = frame['severity'].map(SEVERITY_WEIGHT).fillna(0.5)
    frame['weapon_weight'] = frame['weapon'].map(
        {'none': 0, 'other': 0.2, 'blunt': 0.4, 'blade': 0.6, 'firearm': 0.9, 'explosive': 1.0}
    ).fillna(0)
    frame['hour_slot'] = frame['hour'].astype(int).map(_hour_slot)
    return frame


def _cell_base(frame: pd.DataFrame, as_of: pd.Timestamp, size: float) -> pd.DataFrame:
    recent_start = as_of - pd.Timedelta(days=90)
    history_start = recent_start - pd.Timedelta(days=180)
    frame = frame.copy()
    frame['cell'] = [
        _cell(lat, lon, size) for lat, lon in zip(frame['latitude'], frame['longitude'])
    ]

    rows = []
    for (lat, lon), group in frame.groupby('cell'):
        history = group[(group['when'] >= history_start) & (group['when'] < recent_start)]
        recent = group[group['when'] >= recent_start]
        if len(history) < 2:
            continue

        slot_counts = (
            history.groupby(['day_of_week', 'hour_slot']).size().rename('slot_history_count').reset_index()
        )
        total = len(history)
        for _, slot in slot_counts.iterrows():
            day = int(slot['day_of_week'])
            hour = int(slot['hour_slot'])
            slot_recent = recent[(recent['day_of_week'] == day) & (recent['hour_slot'] == hour)]
            slot_history_count = int(slot['slot_history_count'])
            rows.append({
                'latitude': round(lat, 5),
                'longitude': round(lon, 5),
                'district': history['district'].mode().iat[0],
                'region': history['region'].mode().iat[0],
                'history_count': int(total),
                'history_severity': float(history['severity_weight'].mean()),
                'night_share': float((history['time_band'] == 'night').mean()),
                'weapon_share': float(history['weapon_weight'].mean()),
                'arrest_rate': float(history['arrested'].mean()),
                'category_spread': int(history['category'].nunique()),
                'district_avg': float(total / max(history['district'].nunique(), 1)),
                'month': int(as_of.month),
                'day_of_week': day,
                'hour': hour,
                'slot_history_count': slot_history_count,
                'slot_share': float(slot_history_count / max(total, 1)),
                'recent_count': int(len(slot_recent)),
                'top_category': (
                    slot_recent['category'].mode().iat[0]
                    if len(slot_recent) else history['category'].mode().iat[0]
                ),
            })
    return pd.DataFrame(rows), recent_start, history_start


def _predict_rows(model, boost, rows: pd.DataFrame) -> np.ndarray:
    X = rows[HOTSPOT_FEATURES].astype(float)
    pred = model.predict(X)
    if boost is not None:
        pred = 0.55 * pred + 0.45 * boost.predict(X)
    return np.clip(pred, 0, None)


def _encode_districts(cells: pd.DataFrame, mapping: dict | None = None) -> tuple[pd.DataFrame, dict]:
    cells = cells.copy()
    if mapping is None:
        names = sorted(cells['district'].fillna('Unknown').unique())
        mapping = {name: i for i, name in enumerate(names)}
    cells['district_code'] = cells['district'].fillna('Unknown').map(mapping).fillna(-1).astype(int)
    return cells, mapping


def train(cases, cell_size: float = DEFAULT_CELL, top_n: int = 28, min_cases: int = 3) -> dict:
    frame = _prepare_frame(cases)
    if len(frame) < 80:
        raise ValueError('At least 80 geocoded cases are needed to build hotspots.')

    as_of = pd.to_datetime(frame['date']).max().normalize()
    cells, recent_start, history_start = _cell_base(frame, as_of, cell_size)
    if len(cells) < 25:
        raise ValueError('Not enough location/time cells with history. Add more geocoded cases.')

    # Keep cells with enough overall history; slot rows can be sparse.
    cells = cells[cells['history_count'] >= 2].copy()
    cells, district_mapping = _encode_districts(cells)

    X = cells[HOTSPOT_FEATURES].astype(float)
    y = cells['recent_count'].astype(float)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=RANDOM_STATE,
    )

    forest = RandomForestRegressor(
        n_estimators=260, max_depth=14, min_samples_leaf=2,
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

    importance = {name: float(value) for name, value in zip(HOTSPOT_FEATURES, forest.feature_importances_)}
    metrics = {
        'cells': int(cells[['latitude', 'longitude']].drop_duplicates().shape[0]),
        'slot_rows': int(len(cells)),
        'cell_size_degrees': cell_size,
        'history_start': history_start.date().isoformat(),
        'recent_start': recent_start.date().isoformat(),
        'as_of': as_of.date().isoformat(),
        'mae': float(mean_absolute_error(y_test, combined_test)),
        'r2': float(r2_score(y_test, combined_test)) if len(y_test) > 1 else 0.0,
        'forest_mae': float(mean_absolute_error(y_test, forest_test)),
        'xgboost_mae': float(mean_absolute_error(y_test, boost_test)) if boost_test is not None else None,
        'feature_importance': importance,
        'features': HOTSPOT_FEATURES,
    }

    bundle = {
        'kind': 'hotspot',
        'forest': forest,
        'boost': boost,
        'feature_names': HOTSPOT_FEATURES,
        'district_mapping': district_mapping,
        'metrics': metrics,
        'cell_size': cell_size,
        'as_of': as_of.date().isoformat(),
    }
    record = save_bundle(MODEL_NAME, bundle, metrics)
    bundle['model_id'] = record.pk
    bundle['version'] = record.version

    # Score every observed district/day/hour slot, then pick the best slot per cell.
    scored = cells.copy()
    scored['predicted'] = _predict_rows(forest, boost, scored)
    raw = scored['predicted'] * (0.6 + 0.8 * scored['history_severity']) * (0.75 + scored['slot_share'])
    scored['slot_risk'] = raw

    # Rank within the scored set for a stable 0-100 score.
    scored['risk_score'] = (scored['slot_risk'].rank(pct=True) * 100).round().astype(int).clip(0, 100)

    # Best slot per location cell.
    best = scored.sort_values(['slot_risk', 'predicted'], ascending=False)
    best = best.groupby(['latitude', 'longitude'], as_index=False).first()
    best = best[best['history_count'] >= min_cases]
    best = best.sort_values(['risk_score', 'predicted'], ascending=False).head(top_n)

    results = []
    for _, row in best.iterrows():
        support = min(1.0, row['history_count'] / 12)
        slot_support = min(1.0, row['slot_history_count'] / 4)
        agreement = 1.0
        if boost is not None:
            single = pd.DataFrame([row[HOTSPOT_FEATURES].astype(float)])
            f_pred = float(forest.predict(single)[0])
            b_pred = float(boost.predict(single)[0])
            agreement = 1 - abs(f_pred - b_pred) / max(abs(f_pred) + abs(b_pred), 1)
        confidence = round((0.35 * support + 0.25 * slot_support + 0.40 * agreement) * 100, 1)

        drivers = [
            {'feature': 'district', 'label': 'District', 'value': row['district'], 'weight': round(float(importance.get('district_avg', 0)), 3)},
            {'feature': 'day_of_week', 'label': 'Day of week', 'value': DAY_NAMES[int(row['day_of_week'])], 'weight': round(float(importance.get('day_of_week', 0)), 3)},
            {'feature': 'hour', 'label': 'Hour', 'value': f"{int(row['hour']):02d}:00", 'weight': round(float(importance.get('hour', 0)), 3)},
            {'feature': 'month', 'label': 'Month', 'value': MONTH_NAMES[int(row['month']) - 1], 'weight': round(float(importance.get('month', 0)), 3)},
        ]
        # Add the strongest learned factor too.
        top_learned = max(
            ((name, weight) for name, weight in importance.items() if name not in ('day_of_week', 'hour', 'month')),
            key=lambda item: item[1],
            default=('history_count', 0.0),
        )
        if top_learned[0] not in {d['feature'] for d in drivers}:
            drivers.append({
                'feature': top_learned[0],
                'label': top_learned[0].replace('_', ' ').title(),
                'weight': round(float(top_learned[1]), 3),
            })

        day = int(row['day_of_week'])
        hour = int(row['hour'])
        patrol_window = _slot_label(day, hour)
        results.append({
            'latitude': float(row['latitude']),
            'longitude': float(row['longitude']),
            'district': row['district'],
            'region': row['region'],
            'predicted_count': round(float(row['predicted']), 2),
            'risk_score': int(row['risk_score']),
            'risk_level': _risk_level(int(row['risk_score'])),
            'confidence': confidence,
            'predicted_category': row['top_category'],
            'patrol_window': patrol_window,
            'day_of_week': day,
            'day_name': DAY_NAMES[day],
            'hour': hour,
            'month': int(row['month']),
            'month_name': MONTH_NAMES[int(row['month']) - 1],
            'top_factors': drivers,
            'trend': 'rising' if row['recent_count'] > (row['slot_history_count'] / 2) else 'steady',
            'history_count': int(row['history_count']),
            'recent_count': int(row['recent_count']),
            'slot_history_count': int(row['slot_history_count']),
        })

    return {'bundle': bundle, 'hotspots': results, 'metrics': metrics}


def active_bundle():
    return load_active(MODEL_NAME)
