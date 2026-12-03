"""Offence-type prediction using a random forest and XGBoost ensemble."""
from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd
from django.utils import timezone
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score, log_loss
from sklearn.model_selection import train_test_split

from ai_engine.ml.features import (
    FEATURE_NAMES,
    FeatureEncoder,
    build_frame,
    describe_value,
    encode_target,
    pretty_feature,
)
from ai_engine.ml.registry import load_active, save_bundle

MODEL_NAME = 'crime_type_ensemble'
RANDOM_STATE = 17


def _make_models(class_count: int):
    forest = RandomForestClassifier(
        n_estimators=380,
        max_depth=20,
        min_samples_leaf=2,
        class_weight='balanced_subsample',
        n_jobs=1,
        random_state=RANDOM_STATE,
    )
    try:
        from xgboost import XGBClassifier

        boost = XGBClassifier(
            n_estimators=300,
            max_depth=6,
            learning_rate=0.06,
            subsample=0.9,
            colsample_bytree=0.85,
            reg_lambda=1.2,
            objective='multi:softprob',
            num_class=class_count,
            tree_method='hist',
            n_jobs=1,
            random_state=RANDOM_STATE,
            verbosity=0,
        )
    except Exception:
        boost = None
    return forest, boost


def train(cases) -> dict:
    frame = build_frame(cases)
    frame = frame[frame['category'].notna()].copy()

    counts = frame['category'].value_counts()
    keep = counts[counts >= 4].index
    frame = frame[frame['category'].isin(keep)]
    if len(frame) < 60:
        raise ValueError('At least 60 usable cases are needed to train the offence model.')

    y, classes = encode_target(frame['category'])
    encoder = FeatureEncoder()
    X = encoder.fit_transform(frame)

    stratify = y if min(Counter(y).values()) >= 2 else None
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.22, random_state=RANDOM_STATE, stratify=stratify,
    )

    forest, boost = _make_models(len(classes))
    forest.fit(X_train, y_train)
    forest_proba = forest.predict_proba(X_test)

    boost_proba = None
    if boost is not None:
        boost.fit(X_train, y_train)
        boost_proba = boost.predict_proba(X_test)

    def ensemble_proba(proba_a, proba_b):
        if proba_b is None:
            return proba_a
        return 0.52 * proba_a + 0.48 * proba_b

    combined = ensemble_proba(forest_proba, boost_proba)
    combined = combined / combined.sum(axis=1, keepdims=True)
    predictions = combined.argmax(axis=1)

    def top_k(probas, k=3):
        hits = 0
        for row, truth in zip(probas, y_test):
            if truth in np.argsort(row)[-k:]:
                hits += 1
        return hits / len(y_test) if len(y_test) else 0

    metrics = {
        'samples': int(len(frame)),
        'classes': len(classes),
        'train_samples': int(len(X_train)),
        'test_samples': int(len(X_test)),
        'accuracy': float(accuracy_score(y_test, predictions)),
        'macro_f1': float(f1_score(y_test, predictions, average='macro')),
        'log_loss': float(log_loss(y_test, np.clip(combined, 1e-9, 1))),
        'top3_accuracy': float(top_k(combined)),
        'forest_accuracy': float(accuracy_score(y_test, forest_proba.argmax(axis=1))),
    }
    if boost_proba is not None:
        metrics['xgboost_accuracy'] = float(accuracy_score(y_test, boost_proba.argmax(axis=1)))
    else:
        metrics['xgboost_accuracy'] = None

    reference = frame[FEATURE_NAMES].sample(
        min(700, len(frame)), random_state=RANDOM_STATE,
    ).reset_index(drop=True)

    bundle = {
        'kind': 'crime_type',
        'forest': forest,
        'boost': boost,
        'encoder': encoder,
        'classes': classes,
        'feature_names': FEATURE_NAMES,
        'metrics': metrics,
        'base_rates': dict(Counter(frame['category']).most_common()),
        'reference': reference,
        'trained_at': timezone.now().isoformat(),
    }
    record = save_bundle(MODEL_NAME, bundle, metrics)
    bundle['model_id'] = record.pk
    bundle['version'] = record.version
    return bundle


def predict_case(bundle: dict, case) -> dict:
    frame = build_frame([case])
    return predict_frame(bundle, frame)


def predict_frame(bundle: dict, frame: pd.DataFrame) -> dict:
    encoder = bundle['encoder']
    X = encoder.transform(frame)
    forest_proba = bundle['forest'].predict_proba(X)
    boost = bundle.get('boost')
    if boost is not None:
        combined = 0.52 * forest_proba + 0.48 * boost.predict_proba(X)
    else:
        combined = forest_proba
    combined = combined / combined.sum(axis=1, keepdims=True)

    row = combined[0]
    classes = bundle['classes']
    order = np.argsort(row)[::-1]
    ranked = [
        {'category': classes[i], 'probability': float(row[i])}
        for i in order[:6]
    ]
    return {
        'category': classes[int(order[0])],
        'confidence': float(row[int(order[0])]),
        'probabilities': ranked,
        'features': frame.iloc[0].to_dict(),
        'matrix': X,
        'class_index': int(order[0]),
        'classes': classes,
    }


def predict_frame_batch(bundle: dict, frame: pd.DataFrame) -> list[dict]:
    """Score many rows with one model call instead of one call per case.

    A country-wide five-year dataset contains thousands of cases, so scoring
    each case separately is the difference between seconds and minutes.
    """
    if frame.empty:
        return []

    encoder = bundle['encoder']
    X = encoder.transform(frame)
    forest_proba = bundle['forest'].predict_proba(X)
    boost = bundle.get('boost')
    if boost is not None:
        combined = 0.52 * forest_proba + 0.48 * boost.predict_proba(X)
    else:
        combined = forest_proba
    combined = combined / combined.sum(axis=1, keepdims=True)

    classes = bundle['classes']
    results = []
    for position, features in enumerate(frame.to_dict('records')):
        row = combined[position]
        order = np.argsort(row)[::-1]
        ranked = [
            {'category': classes[i], 'probability': float(row[i])}
            for i in order[:6]
        ]
        results.append({
            'case_id': features.get('case_id'),
            'category': classes[int(order[0])],
            'confidence': float(row[int(order[0])]),
            'probabilities': ranked,
            'features': features,
            'class_index': int(order[0]),
            'classes': classes,
        })
    return results



def active_bundle():
    return load_active(MODEL_NAME)


def fallback_prediction(cases) -> dict:
    """Frequency fallback used before the first training run."""
    counts = Counter()
    for case in cases:
        if case.category_id:
            counts[case.category.name] += 1
    total = sum(counts.values()) or 1
    ranked = [{'category': name, 'probability': n / total} for name, n in counts.most_common(6)]
    if not ranked:
        return {'category': 'Insufficient data', 'confidence': 0, 'probabilities': []}
    return {
        'category': ranked[0]['category'],
        'confidence': ranked[0]['probability'],
        'probabilities': ranked,
    }


def explain_text(result: dict, top_features: list[dict]) -> str:
    lines = []
    for item in top_features[:4]:
        feature = pretty_feature(item['feature'])
        value = describe_value(item['feature'], item.get('value'))
        direction = 'raised' if item.get('contribution', 0) > 0 else 'lowered'
        lines.append(f'{feature} ({value}) {direction} the score')
    if not lines:
        return f"The model settled on {result['category']} from the recorded case pattern."
    return f"{result['category']} was chosen because: " + '; '.join(lines) + '.'
