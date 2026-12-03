"""Case linkage using TF-IDF cosine similarity and a Naive Bayes prior."""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity, linear_kernel
from sklearn.model_selection import train_test_split
from sklearn.naive_bayes import MultinomialNB

from ai_engine.ml.features import mo_family
from ai_engine.ml.registry import load_active, save_bundle
from ai_engine.services.mo import case_mo_names, case_text, matched_codes

MODEL_NAME = 'case_linkage'
RANDOM_STATE = 37
MIN_SCORE = 46
# A full N x N similarity matrix becomes hundreds of megabytes on a
# country-wide dataset. Limit linkage to the recent window that actually needs
# suggestions and score one row at a time.
MAX_LINK_CASES = 3500
MAX_RECENT_CASES = 450


def _document(case) -> str:
    mo_names = case_mo_names(case)
    rule_names = [name for _, _, name in matched_codes(case_text(case))]
    tags = ' '.join(sorted(set(mo_names + rule_names)))
    return ' '.join(filter(None, [
        case_text(case),
        case.offence.name if case.offence_id else '',
        case.category.name if case.category_id else '',
        case.district.name if case.district_id else '',
        tags,
    ]))


def _vectorizer() -> TfidfVectorizer:
    return TfidfVectorizer(
        lowercase=True,
        stop_words='english',
        ngram_range=(1, 2),
        min_df=2,
        max_features=2500,
        sublinear_tf=True,
    )


def train(cases) -> dict:
    cases = [case for case in cases if case.category_id]
    if len(cases) < 60:
        raise ValueError('At least 60 cases are needed for case linkage.')

    documents = [_document(case) for case in cases]
    labels = [mo_family(doc) for doc in documents]

    texts_train, texts_test, y_train, y_test = train_test_split(
        documents, labels, test_size=0.22, random_state=RANDOM_STATE,
        stratify=labels if min(pd.Series(labels).value_counts()) >= 2 else None,
    )
    eval_vectorizer = _vectorizer()
    X_train = eval_vectorizer.fit_transform(texts_train)
    X_test = eval_vectorizer.transform(texts_test)
    nb_eval = MultinomialNB(alpha=0.6)
    nb_eval.fit(X_train, y_train)
    nb_accuracy = float(nb_eval.score(X_test, y_test))

    vectorizer = _vectorizer()
    matrix = vectorizer.fit_transform(documents)
    nb = MultinomialNB(alpha=0.6)
    nb.fit(matrix, labels)

    metrics = {
        'cases': len(cases),
        'vocabulary': len(vectorizer.vocabulary_),
        'nb_accuracy': nb_accuracy,
        'mo_classes': sorted(set(labels)),
    }
    bundle = {
        'kind': 'case_linkage',
        'vectorizer': vectorizer,
        'nb': nb,
        'metrics': metrics,
    }
    record = save_bundle(MODEL_NAME, bundle, metrics)
    bundle['model_id'] = record.pk
    bundle['version'] = record.version
    return bundle


def generate_suggestions(cases, recent_days: int = 300, per_case: int = 4,
                         lookback_days: int = 540) -> list[dict]:
    """Score newer cases against older ones and return the strongest pairs."""
    bundle, _ = load_active(MODEL_NAME)
    if bundle is None:
        raise RuntimeError('The linkage model has not been trained yet.')

    vectorizer = bundle['vectorizer']
    nb = bundle['nb']

    ordered = sorted(cases, key=lambda case: case.pk)
    latest = max((case.date_occurred or case.date_reported) for case in ordered)
    recent_cut = latest - timedelta(days=recent_days)
    oldest = latest - timedelta(days=lookback_days)

    # Only cases inside the comparison window are needed. The most recent
    # slice is kept when the country-wide dataset is very large.
    ordered = [
        case for case in ordered
        if (case.date_occurred or case.date_reported) >= oldest
    ]
    if len(ordered) > MAX_LINK_CASES:
        ordered = ordered[-MAX_LINK_CASES:]

    documents = [_document(case) for case in ordered]
    matrix = vectorizer.transform(documents)
    nb_proba = nb.predict_proba(matrix)
    nb_norms = np.linalg.norm(nb_proba, axis=1)
    nb_norms[nb_norms == 0] = 1.0

    recent_indices = [
        index for index, case in enumerate(ordered)
        if (case.date_occurred or case.date_reported) >= recent_cut
    ]
    if len(recent_indices) > MAX_RECENT_CASES:
        recent_indices = recent_indices[-MAX_RECENT_CASES:]

    mo_cache = {}

    def mo_set(case):
        if case.pk not in mo_cache:
            mo_cache[case.pk] = (
                set(case_mo_names(case))
                | {name for _, _, name in matched_codes(case_text(case))}
            )
        return mo_cache[case.pk]

    suggestions = []
    seen = set()
    for i in recent_indices:
        case_a = ordered[i]
        case_date = case_a.date_occurred or case_a.date_reported
        scores = linear_kernel(matrix[i:i + 1], matrix).ravel()
        scores[i] = 0
        for j in np.argsort(scores)[::-1][:per_case * 3]:
            j = int(j)
            case_b = ordered[j]
            other_date = case_b.date_occurred or case_b.date_reported
            if other_date < oldest:
                continue
            pair = (min(i, j), max(i, j))
            if pair in seen:
                continue
            seen.add(pair)

            text_score = float(scores[j])
            nb_score = float(
                np.dot(nb_proba[i], nb_proba[j]) / (nb_norms[i] * nb_norms[j])
            )
            weapon_match = int(case_a.weapon_type == case_b.weapon_type and case_a.weapon_type != 'none')
            mo_a = mo_set(case_a)
            mo_b = mo_set(case_b)
            shared = sorted(mo_a & mo_b)
            union = mo_a | mo_b
            mo_jaccard = len(shared) / len(union) if union else 0
            same_district = int(case_a.district_id == case_b.district_id)
            same_suspect = int(
                (case_a.suspect_name or '').strip().lower()
                == (case_b.suspect_name or '').strip().lower()
                and (case_a.suspect_name or '').strip().lower() not in ('', 'unknown', 'unknown male', 'unknown female')
            )

            score = 100 * (
                0.44 * text_score
                + 0.22 * nb_score
                + 0.16 * weapon_match
                + 0.10 * mo_jaccard
                + 0.08 * same_district
            )
            if same_suspect:
                score += 14
            if weapon_match and shared:
                score += 4
            score = int(max(0, min(100, round(score))))

            if score < MIN_SCORE:
                continue

            reasons = []
            if text_score >= 0.35:
                reasons.append(f'description similarity {text_score * 100:.0f}%')
            if shared:
                reasons.append('shared modus operandi: ' + ', '.join(shared[:4]))
            if weapon_match:
                reasons.append(f'same weapon family ({case_a.get_weapon_type_display()})')
            if same_suspect:
                reasons.append('same named suspect')
            if same_district:
                reasons.append('same district')
            if not reasons:
                reasons.append('similar offence wording')

            suggestions.append({
                'case_a_id': case_a.pk if case_a.pk < case_b.pk else case_b.pk,
                'case_b_id': case_b.pk if case_a.pk < case_b.pk else case_a.pk,
                'score': score,
                'cosine_score': round(text_score, 4),
                'nb_probability': round(nb_score, 4),
                'shared_mo': shared,
                'weapon_match': bool(weapon_match),
                'same_suspect': bool(same_suspect),
                'same_gang': bool(score >= 72 and (shared or weapon_match or same_suspect)),
                'factor_breakdown': {
                    'text_similarity': round(text_score, 4),
                    'naive_bayes_similarity': round(nb_score, 4),
                    'weapon_match': bool(weapon_match),
                    'mo_overlap': round(mo_jaccard, 4),
                    'same_district': bool(same_district),
                    'same_suspect': bool(same_suspect),
                },
                'explanation': '; '.join(reasons).capitalize() + '.',
            })

    suggestions.sort(key=lambda item: item['score'], reverse=True)
    # Keep a strong, varied set rather than dozens of pairs from one series.
    kept = []
    per_case_count = {}
    for item in suggestions:
        count = per_case_count.get(item['case_a_id'], 0) + per_case_count.get(item['case_b_id'], 0)
        if count >= per_case:
            continue
        kept.append(item)
        per_case_count[item['case_a_id']] = per_case_count.get(item['case_a_id'], 0) + 1
        per_case_count[item['case_b_id']] = per_case_count.get(item['case_b_id'], 0) + 1
    return kept[:160]
