"""Local explanations for the offence model: SHAP and a LIME surrogate."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

from ai_engine.ml.features import FEATURE_NAMES, describe_value, pretty_feature

GROUPS = {
    'time': ['time_band', 'hour', 'day_of_week', 'month', 'is_weekend'],
    'district': ['district', 'region'],
    'mo': ['mo_family', 'weapon'],
}
GROUP_LABELS = {'time': 'Time pattern', 'district': 'Location', 'mo': 'Modus operandi'}


def group_for(feature: str) -> str:
    for group, members in GROUPS.items():
        if feature in members:
            return group
    return 'other'


def ensemble_proba(bundle: dict, X: np.ndarray) -> np.ndarray:
    forest = bundle['forest'].predict_proba(X)
    boost = bundle.get('boost')
    if boost is None:
        return forest
    return 0.52 * forest + 0.48 * boost.predict_proba(X)


def _shap_vector(raw, class_index: int) -> np.ndarray:
    if isinstance(raw, list):
        selected = raw[class_index] if class_index < len(raw) else raw[-1]
        selected = np.asarray(selected)
        return selected[0] if selected.ndim > 1 else selected
    raw = np.asarray(raw)
    if raw.ndim == 3:
        return raw[0, :, class_index]
    if raw.ndim == 2:
        return raw[0]
    return raw


def shap_values(bundle: dict, X_row: np.ndarray, class_index: int, top_n: int = 7) -> dict:
    """Return the signed SHAP contribution of each feature for one prediction."""
    import shap

    model = bundle.get('boost') or bundle['forest']
    matrix = X_row if X_row.ndim == 2 else X_row.reshape(1, -1)
    explainer = shap.TreeExplainer(model)
    raw = explainer.shap_values(matrix)
    values = _shap_vector(raw, class_index)
    base = explainer.expected_value
    if isinstance(base, (list, np.ndarray)):
        base_arr = np.asarray(base).ravel()
        base_value = float(base_arr[class_index]) if class_index < len(base_arr) else float(base_arr[0])
    else:
        base_value = float(base)

    names = bundle['feature_names']
    row = matrix[0]
    ranked = sorted(
        (
            {
                'feature': name,
                'value': row[i].item() if hasattr(row[i], 'item') else row[i],
                'contribution': float(values[i]),
                'group': group_for(name),
            }
            for i, name in enumerate(names)
        ),
        key=lambda item: abs(item['contribution']),
        reverse=True,
    )
    for item in ranked:
        item['label'] = pretty_feature(item['feature'])
        item['display_value'] = describe_value(item['feature'], item['value'])
    return {
        'method': 'shap',
        'base_value': base_value,
        'output_value': base_value + float(values.sum()),
        'features': ranked[:top_n],
        'all_features': ranked,
    }


def shap_narrative(result: dict, explanation: dict) -> str:
    pieces = []
    for item in explanation['features'][:4]:
        if item['group'] == 'other':
            continue
        verb = 'pointed towards' if item['contribution'] > 0 else 'weighed against'
        pieces.append(f"{item['label'].lower()} ({item['display_value']}) {verb} this reading")
    if not pieces:
        pieces = [
            f"{item['label'].lower()} ({item['display_value']}) was the strongest signal"
            for item in explanation['features'][:3]
        ]
    return (
        f"The assessment favours {result['category']} at {result['confidence'] * 100:.0f}% confidence. "
        + '; '.join(pieces) + '.'
    )


def lime_values(bundle: dict, frame: pd.DataFrame, class_index: int,
                top_n: int = 3, samples: int = 420, seed: int = 31) -> dict:
    """Classic local surrogate: perturb the case, score it, fit a weighted ridge."""
    rng = np.random.default_rng(seed)
    reference = bundle.get('reference')
    if reference is None or len(reference) == 0:
        return {'method': 'lime', 'features': [], 'narrative': 'No reference sample available.'}

    base = frame.iloc[0]
    feature_count = len(FEATURE_NAMES)
    mask = rng.random((samples, feature_count)) < 0.5
    mask[0, :] = True
    # Always leave at least one feature on in each perturbation.
    empty = mask.sum(axis=1) == 0
    mask[empty, rng.integers(0, feature_count, size=empty.sum())] = True

    synthetic = pd.DataFrame(
        np.tile(base[FEATURE_NAMES].to_numpy(dtype=object), (samples, 1)),
        columns=FEATURE_NAMES,
    )
    for col_index, column in enumerate(FEATURE_NAMES):
        reference_values = reference[column].to_numpy()
        replace = ~mask[:, col_index]
        if replace.any():
            picks = rng.integers(0, len(reference_values), size=int(replace.sum()))
            synthetic.loc[replace, column] = reference_values[picks]

    X_synth = bundle['encoder'].transform(synthetic)
    scores = ensemble_proba(bundle, X_synth)[:, class_index]

    distances = np.abs(mask.astype(float) - 1).sum(axis=1) / feature_count
    weights = np.exp(-(distances ** 2) / 0.55)
    proxy = Ridge(alpha=1.0)
    proxy.fit(mask.astype(float), scores, sample_weight=weights)
    coefficients = proxy.coef_

    ranked = sorted(
        (
            {
                'feature': name,
                'value': base[name].item() if hasattr(base[name], 'item') else base[name],
                'contribution': float(coefficients[i]),
                'group': group_for(name),
            }
            for i, name in enumerate(FEATURE_NAMES)
        ),
        key=lambda item: abs(item['contribution']),
        reverse=True,
    )
    for item in ranked:
        item['label'] = pretty_feature(item['feature'])
        item['display_value'] = describe_value(item['feature'], item['value'])

    top = ranked[:top_n]
    reasons = []
    for item in top:
        group = GROUP_LABELS.get(item['group'], 'Case detail')
        reasons.append(f"{group}: {item['label'].lower()} was {item['display_value']}")
    narrative = 'Top 3 reasons — ' + '; '.join(reasons) + '.'

    return {
        'method': 'lime',
        'features': top,
        'all_features': ranked,
        'local_accuracy': float(proxy.score(mask.astype(float), scores, sample_weight=weights)),
        'narrative': narrative,
    }


def global_importance(bundle: dict, top_n: int = 10) -> list[dict]:
    forest = bundle['forest']
    if not hasattr(forest, 'feature_importances_'):
        return []
    values = forest.feature_importances_
    names = bundle['feature_names']
    ranked = sorted(
        (
            {
                'feature': name,
                'label': pretty_feature(name),
                'importance': float(values[i]),
                'group': group_for(name),
            }
            for i, name in enumerate(names)
        ),
        key=lambda item: item['importance'],
        reverse=True,
    )
    return ranked[:top_n]
