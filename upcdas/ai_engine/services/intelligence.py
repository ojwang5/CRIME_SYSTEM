"""Coordination layer that turns trained models into stored intelligence.

The management command and the on-demand case screens both call into this
module so that the database always holds one consistent view of the analysis.
"""
from __future__ import annotations

import hashlib
import math
from datetime import timedelta

import numpy as np
import pandas as pd
from django.db import transaction
from django.utils import timezone

from ai_engine.ml import case_linker, crime_type, explain, hotspots, patrol, repeat_offender, sms
from ai_engine.ml.features import FEATURE_NAMES, SEVERITY_WEIGHT, build_frame
from ai_engine.ml.registry import active_model
from ai_engine.models import (
    AISettings, Alert, CaseLinkSuggestion, CasePrediction, Hotspot, MLModel, Offender,
    PatrolPlan, PredictionExplanation,
)
from ai_engine.services.mo import tag_cases
from core.models import District, Region
from crimes.models import CrimeCase, CrimeCategory

CASE_MODEL = crime_type.MODEL_NAME


def jsonable(value):
    """Make numpy / pandas / date values safe for a JSONField."""
    if value is None:
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return round(value, 6)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (np.ndarray, list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return value


def _category_map() -> dict:
    return {category.name: category for category in CrimeCategory.objects.all()}


def _region_map() -> dict:
    return {region.name: region for region in Region.objects.all()}


def _district_map() -> dict:
    return {(district.name, district.region.name): district for district in District.objects.select_related('region')}


def _active(name: str):
    return active_model(name)


# --- Case-level predictions -------------------------------------------------
def score_cases(cases, bundle, model_record, batch: bool = True) -> int:
    """Persist the offence-type assessment for every supplied case."""
    cases = list(cases)
    if not cases:
        return 0
    categories = _category_map()
    now = timezone.now()
    records = []

    # Score the whole batch in one model call. Falling back to per-case scoring
    # keeps a single malformed row from losing every prediction.
    try:
        frame = build_frame(cases)
        results = crime_type.predict_frame_batch(bundle, frame)
    except Exception:
        results = []
        for case in cases:
            try:
                result = crime_type.predict_case(bundle, case)
            except Exception:
                continue
            result['case_id'] = case.pk
            results.append(result)

    case_by_id = {case.pk: case for case in cases}
    for result in results:
        case = case_by_id.get(result.get('case_id'))
        if case is None:
            continue
        features = {
            name: jsonable(result['features'].get(name))
            for name in FEATURE_NAMES
        }
        records.append(CasePrediction(
            case=case,
            predicted_category=categories.get(result['category']),
            confidence=jsonable(result['confidence']) or 0,
            probabilities=jsonable(result['probabilities']),
            features=features,
            base_model='Random forest + XGBoost',
            model=model_record,
            created_at=now,
        ))

    if not records:
        return 0
    case_ids = [case.pk for case in cases]
    with transaction.atomic():
        # SQLite and some MySQL configurations reject a single IN list with
        # thousands of values, so clear predictions in safe chunks.
        for offset in range(0, len(case_ids), 500):
            CasePrediction.objects.filter(
                case_id__in=case_ids[offset:offset + 500]
            ).delete()
        if batch:
            CasePrediction.objects.bulk_create(records, batch_size=400)
        else:
            for record in records:
                record.save()
    return len(records)


def predict_one(case, bundle=None) -> CasePrediction | None:
    """Predict a single case and store the result (used by the case screen)."""
    if bundle is None:
        bundle, record = crime_type.active_bundle()
    else:
        record = _active(CASE_MODEL)
    if not bundle:
        return None
    score_cases([case], bundle, record, batch=False)
    return CasePrediction.objects.filter(case=case).first()


def _persist_explanation(case, result, method: str, payload: dict, model_record):
    label = result['category']
    PredictionExplanation.objects.filter(case=case, method=method).delete()
    return PredictionExplanation.objects.create(
        method=method,
        target_type='case',
        target_id=case.pk,
        case=case,
        label=label,
        base_value=jsonable(payload.get('base_value')),
        output_value=jsonable(payload.get('output_value')),
        top_features=jsonable(payload.get('features', [])),
        narrative=payload.get('narrative', ''),
        model=model_record,
        created_at=timezone.now(),
    )


def explain_case(case, bundle=None, force: bool = False) -> dict:
    """Return and cache SHAP and LIME explanations for one case."""
    if bundle is None:
        bundle, record = crime_type.active_bundle()
    else:
        record = _active(CASE_MODEL)
    if not bundle:
        return {'shap': None, 'lime': None, 'prediction': None}

    prediction = CasePrediction.objects.filter(case=case).select_related('predicted_category').first()
    if prediction is None:
        prediction = predict_one(case, bundle)

    shap_row = None if force else PredictionExplanation.objects.filter(case=case, method='shap').first()
    lime_row = None if force else PredictionExplanation.objects.filter(case=case, method='lime').first()

    result = None
    if shap_row is None or lime_row is None:
        result = crime_type.predict_case(bundle, case)
    if shap_row is None and result is not None:
        payload = explain.shap_values(bundle, result['matrix'], result['class_index'])
        payload['narrative'] = explain.shap_narrative(result, payload)
        shap_row = _persist_explanation(case, result, 'shap', payload, record)
    if lime_row is None and result is not None:
        payload = explain.lime_values(
            bundle, pd.DataFrame([result['features']]), result['class_index'],
        )
        lime_row = _persist_explanation(case, result, 'lime', payload, record)

    return {'shap': shap_row, 'lime': lime_row, 'prediction': prediction}


# --- Hotspots ----------------------------------------------------------------
def persist_hotspots(payload: dict, model_record) -> int:
    results = payload.get('hotspots', [])
    metrics = payload.get('metrics', {})
    regions = _region_map()
    districts = _district_map()
    categories = _category_map()
    cell_size = float(metrics.get('cell_size_degrees') or hotspots.DEFAULT_CELL)
    as_of = metrics.get('as_of')
    try:
        as_of_date = timezone.datetime.fromisoformat(as_of).date()
    except (TypeError, ValueError):
        as_of_date = timezone.localdate()

    period_start = as_of_date + timedelta(days=1)
    period_end = period_start + timedelta(days=90)
    radius = max(2.0, round(cell_size * 111 / 2, 1))
    now = timezone.now()

    objects = []
    for item in results:
        region = regions.get(item.get('region'))
        if region is None:
            continue
        district = districts.get((item.get('district'), item.get('region')))
        lat, lon = item.get('latitude'), item.get('longitude')
        geometry = {
            'type': 'Polygon',
            'coordinates': [[
                [lon - cell_size / 2, lat - cell_size / 2],
                [lon + cell_size / 2, lat - cell_size / 2],
                [lon + cell_size / 2, lat + cell_size / 2],
                [lon - cell_size / 2, lat + cell_size / 2],
                [lon - cell_size / 2, lat - cell_size / 2],
            ]],
        }
        # Store the predicted time slot in top_factors context for display.
        top_factors = list(item.get('top_factors', []))
        top_factors.append({'feature': 'predicted_day', 'label': 'Predicted day', 'value': item.get('day_name', ''), 'weight': 0})
        top_factors.append({'feature': 'predicted_hour', 'label': 'Predicted hour', 'value': f"{int(item.get('hour', 0)):02d}:00", 'weight': 0})
        top_factors.append({'feature': 'predicted_month', 'label': 'Predicted month', 'value': item.get('month_name', ''), 'weight': 0})

        objects.append(Hotspot(
            region=region,
            district=district,
            period_start=period_start,
            period_end=period_end,
            geometry=geometry,
            center_lat=lat,
            center_lon=lon,
            radius_km=radius,
            size=int(item.get('history_count') or 0),
            predicted_count=jsonable(item.get('predicted_count')) or 0,
            risk_score=int(item.get('risk_score') or 0),
            risk_level=item.get('risk_level') or 'low',
            confidence=jsonable(item.get('confidence')) or 0,
            predicted_category=categories.get(item.get('predicted_category')),
            top_factors=jsonable(top_factors),
            patrol_window=item.get('patrol_window', ''),
            trend=item.get('trend', ''),
            model=model_record,
            created_at=now,
        ))

    with transaction.atomic():
        Hotspot.objects.all().delete()
        Hotspot.objects.bulk_create(objects, batch_size=200)
    return len(objects)


# --- Patrol plans ------------------------------------------------------------
def persist_patrol_plans(plans: list[dict], model_record) -> int:
    districts = _district_map()
    categories = _category_map()
    now = timezone.now()
    objects = []
    for plan in plans:
        district = districts.get((plan.get('district'), plan.get('region')))
        if district is None:
            # Fall back to a district matching by name when the region differs.
            district = next(
                (value for (name, _), value in districts.items() if name == plan.get('district')),
                None,
            )
        if district is None:
            continue
        objects.append(PatrolPlan(
            district=district,
            day_of_week=int(plan.get('day_of_week') or 0),
            hour_start=int(plan.get('hour_start') or 0),
            hour_end=int(plan.get('hour_end') or 23),
            priority=plan.get('priority') or 'medium',
            expected_category=categories.get(plan.get('expected_category')),
            confidence=jsonable(plan.get('confidence')) or 0,
            expected_cases=jsonable(plan.get('expected_cases')) or 0,
            latitude=jsonable(plan.get('latitude')),
            longitude=jsonable(plan.get('longitude')),
            radius_km=3.0,
            top_factors=jsonable(plan.get('top_factors', [])),
            rationale=plan.get('rationale', ''),
            model=model_record,
            generated_at=now,
        ))
    with transaction.atomic():
        PatrolPlan.objects.all().delete()
        PatrolPlan.objects.bulk_create(objects, batch_size=200)
    return len(objects)


# --- Offenders ---------------------------------------------------------------
def _profile_reference(key: str) -> str:
    digest = hashlib.sha1(key.encode('utf-8')).hexdigest()[:10].upper()
    return f'OFF-{digest}'


def persist_offenders(bundle: dict, profiles: list[dict], model_record) -> int:
    districts = _district_map()
    now = timezone.now()
    objects = []
    for profile in profiles:
        scored = repeat_offender.score_profile(bundle, profile)
        probability = scored['probability']
        level = scored['level']
        district = None
        if profile.get('district_id'):
            district = District.objects.filter(pk=profile['district_id']).first()
        objects.append(Offender(
            profile_reference=_profile_reference(profile['key']),
            full_name=profile['name'],
            gender=profile.get('gender') or 'unknown',
            age=profile.get('age'),
            district=district,
            wanted=probability >= 0.6,
            dangerous=level == 'critical',
            repeat_offender_count=max(0, len(profile['cases']) - 1),
            arrest_count=profile.get('arrest_count') or 0,
            prior_convictions=profile.get('prior_convictions') or 0,
            bail_status=profile.get('bail_status') or 'not_granted',
            last_arrest_date=profile.get('last_arrest_date'),
            risk_probability=probability,
            risk_level=level,
            risk_factors=jsonable(scored['factors']),
            last_assessed_at=now,
            notes=f"Leading offence: {profile.get('top_category', 'Not recorded')}.",
        ))

    with transaction.atomic():
        Offender.objects.all().delete()
        Offender.objects.bulk_create(objects, batch_size=200)
        saved = {offender.full_name: offender for offender in Offender.objects.all()}
        links = []
        for profile in profiles:
            offender = saved.get(profile['name'])
            if offender is None:
                continue
            for case_id in profile['cases']:
                links.append(Offender.prior_cases.through(offender_id=offender.pk, crimecase_id=case_id))
        if links:
            Offender.prior_cases.through.objects.bulk_create(links, batch_size=400)
    return len(objects)


# --- Case links --------------------------------------------------------------
def persist_links(suggestions: list[dict]) -> int:
    case_ids = set()
    for item in suggestions:
        case_ids.add(item['case_a_id'])
        case_ids.add(item['case_b_id'])
    cases = {case.pk: case for case in CrimeCase.objects.filter(pk__in=case_ids)}

    # Reviews already recorded by officers are kept; only the unreviewed queue
    # is rebuilt, so a refresh cannot discard someone's decision or duplicate
    # a pair that has already been actioned.
    reviewed = set(
        CaseLinkSuggestion.objects.exclude(status='pending').values_list(
            'case_a_id', 'case_b_id',
        )
    )
    seen = set()
    objects = []
    now = timezone.now()
    for item in suggestions:
        case_a = cases.get(item['case_a_id'])
        case_b = cases.get(item['case_b_id'])
        if case_a is None or case_b is None:
            continue
        pair = (case_a.pk, case_b.pk)
        reverse = (case_b.pk, case_a.pk)
        if pair in reviewed or reverse in reviewed or pair in seen:
            continue
        seen.add(pair)
        objects.append(CaseLinkSuggestion(
            case_a=case_a,
            case_b=case_b,
            score=item['score'],
            cosine_score=item['cosine_score'],
            nb_probability=item['nb_probability'],
            shared_mo=jsonable(item['shared_mo']),
            factor_breakdown=jsonable(item['factor_breakdown']),
            explanation=item['explanation'],
            same_gang=item['same_gang'],
            created_at=now,
        ))

    with transaction.atomic():
        CaseLinkSuggestion.objects.filter(status='pending').delete()
        CaseLinkSuggestion.objects.bulk_create(objects, batch_size=200)
    return len(objects)


# --- Alerts ------------------------------------------------------------------
def generate_alerts(cases, predictions, hotspots_qs, links_by_case, offenders_by_name,
                    limit: int = 60) -> int:
    """Score cases with the SMS rules and store the actionable queue."""
    priority_for_level = {'critical': 'urgent', 'high': 'priority', 'medium': 'routine'}
    now = timezone.now()
    alerts = []

    ranked = []
    for case in cases:
        prediction = predictions.get(case.pk)
        severity = SEVERITY_WEIGHT.get(
            case.category.severity if case.category_id else 'medium', 0.5,
        )
        confidence = prediction.confidence if prediction else 0
        ranked.append((confidence * 0.6 + severity * 0.4, case, prediction))
    ranked.sort(key=lambda item: item[0], reverse=True)

    for _, case, prediction in ranked[:limit]:
        severity = case.category.severity if case.category_id else 'medium'
        confidence = prediction.confidence if prediction else 0
        if confidence < 0.35 and severity not in ('high', 'critical'):
            continue

        offender = offenders_by_name.get((case.suspect_name or '').strip().lower())
        repeat_probability = offender.risk_probability if offender else 0
        linked = links_by_case.get(case.pk, 0)
        hotspot_risk = 0
        if case.district_id:
            nearby = [
                hotspot.risk_score for hotspot in hotspots_qs
                if hotspot.district_id == case.district_id
            ]
            hotspot_risk = max(nearby) if nearby else 0

        result = sms.prioritise(
            case,
            confidence=confidence,
            hotspot_risk=hotspot_risk,
            repeat_probability=repeat_probability,
            linked_cases=linked,
        )
        alerts.append(Alert(
            case=case,
            alert_type='case_risk',
            level=result['level'],
            status='pending',
            message=result['message'],
            priority_score=result['score'],
            priority=result['priority'],
            recipient_role=result['recipient_role'],
            rule_factors=jsonable(result['factors']),
            created_at=now,
        ))

    # Hotspot advisories - a small number, only where the risk is real.
    top_hotspots = [hotspot for hotspot in hotspots_qs if hotspot.risk_score >= 62][:6]
    for hotspot in top_hotspots:
        category = hotspot.predicted_category.name if hotspot.predicted_category_id else 'Crime'
        district = hotspot.district.name if hotspot.district_id else hotspot.region.name
        level = 'critical' if hotspot.risk_score >= 80 else 'high'
        message = (
            f"{level.upper()} {hotspot.risk_score}: {category} hotspot in {district}. "
            f"Patrol {hotspot.patrol_window or 'peak hours'}."
        )[:160]
        alerts.append(Alert(
            hotspot=hotspot,
            alert_type='hotspot',
            level=level,
            status='pending',
            message=message,
            priority_score=hotspot.risk_score,
            priority=priority_for_level[level],
            recipient_role='regional_commander' if level == 'high' else 'national_duty',
            rule_factors=jsonable([
                {'rule': 'Hotspot risk score', 'points': hotspot.risk_score,
                 'detail': f'Predicted {hotspot.predicted_count:.1f} cases in the next 90 days'},
                {'rule': 'Estimated confidence', 'points': round(hotspot.confidence, 1),
                 'detail': f'{hotspot.confidence:.0f}% model agreement'},
            ]),
            created_at=now,
        ))

    with transaction.atomic():
        Alert.objects.filter(status='pending', alert_type__in=['case_risk', 'hotspot']).delete()
        Alert.objects.bulk_create(alerts, batch_size=200)
    return len(alerts)


# --- Full pipeline -----------------------------------------------------------
def run_pipeline(cases, explain_limit: int = 12, progress=None) -> dict:
    """Train every model and refresh the stored analysis for the given cases."""
    cases = list(cases)
    if len(cases) < 60:
        raise ValueError('At least 60 case records are needed before training.')

    def note(message):
        if progress:
            progress(message)

    settings_obj = AISettings.load()
    summary = {}
    note(f'Tagging modus operandi for {len(cases)} cases')
    tag_cases(cases)

    note('Training offence-type model (random forest + XGBoost)')
    case_bundle = crime_type.train(cases)
    case_record = _active(crime_type.MODEL_NAME)
    note('Scoring recorded cases')
    scored = score_cases(cases, case_bundle, case_record)
    summary['scored_cases'] = scored
    summary['case_metrics'] = case_bundle['metrics']

    if explain_limit:
        recent = sorted(
            cases, key=lambda case: case.date_occurred or case.date_reported, reverse=True,
        )[:explain_limit]
        note(f'Building SHAP and LIME explanations for {len(recent)} recent cases')
        explanations = 0
        for case in recent:
            try:
                explain_case(case, case_bundle, force=True)
                explanations += 1
            except Exception:
                continue
        summary['explanations'] = explanations

    note('Building hotspot forecast (district + day of week + hour + month)')
    hotspot_payload = hotspots.train(
        cases,
        cell_size=float(getattr(settings_obj, 'hotspot_cell_degrees', hotspots.DEFAULT_CELL) or hotspots.DEFAULT_CELL),
        top_n=int(getattr(settings_obj, 'hotspot_top_n', 28) or 28),
        min_cases=int(getattr(settings_obj, 'hotspot_min_cases', 3) or 3),
    )
    summary['hotspots'] = persist_hotspots(hotspot_payload, _active(hotspots.MODEL_NAME))
    summary['hotspot_metrics'] = hotspot_payload['metrics']

    note('Preparing patrol timing plans')
    patrol_bundle = patrol.train(cases)
    plans = patrol.build_plans(patrol_bundle, cases)
    summary['patrol_plans'] = persist_patrol_plans(plans, _active(patrol.MODEL_NAME))
    summary['patrol_metrics'] = patrol_bundle['metrics']

    note('Assessing repeat-offender risk')
    offender_bundle = repeat_offender.train(cases)
    summary['offenders'] = persist_offenders(
        offender_bundle, offender_bundle['profiles'], _active(repeat_offender.MODEL_NAME),
    )
    summary['offender_metrics'] = offender_bundle['metrics']

    note('Linking similar cases')
    case_linker.train(cases)
    suggestions = case_linker.generate_suggestions(cases)
    summary['links'] = persist_links(suggestions)
    link_record = _active(case_linker.MODEL_NAME)
    summary['link_metrics'] = link_record.metrics if link_record else {}

    note('Prioritising alerts')
    predictions = {p.case_id: p for p in CasePrediction.objects.select_related('predicted_category')}
    links_by_case = {}
    for link in CaseLinkSuggestion.objects.filter(status='pending'):
        links_by_case[link.case_a_id] = links_by_case.get(link.case_a_id, 0) + 1
        links_by_case[link.case_b_id] = links_by_case.get(link.case_b_id, 0) + 1
    offenders_by_name = {
        (offender.full_name or '').strip().lower(): offender
        for offender in Offender.objects.all()
    }
    summary['alerts'] = generate_alerts(
        cases, predictions, list(Hotspot.objects.all()), links_by_case, offenders_by_name,
    )
    summary['models'] = list(MLModel.objects.filter(is_active=True).values_list('name', flat=True))
    return summary
