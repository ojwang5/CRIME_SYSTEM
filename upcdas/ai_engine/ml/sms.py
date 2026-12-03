"""Rule-based SMS prioritisation for command notifications."""
from __future__ import annotations

from ai_engine.ml.features import SEVERITY_WEIGHT

SEVERITY_POINTS = {'low': 5, 'medium': 15, 'high': 28, 'critical': 40}
RECIPIENT_BY_LEVEL = {
    'critical': 'national_duty',
    'high': 'regional_commander',
    'medium': 'district_commander',
}


def prioritise(case, confidence: float = 0.0, hotspot_risk: int = 0,
               repeat_probability: float = 0.0, linked_cases: int = 0) -> dict:
    severity = case.category.severity if case.category_id else 'medium'
    severity_weight = SEVERITY_WEIGHT.get(severity, 0.5)
    confidence = max(0.0, min(1.0, float(confidence or 0.0)))

    confidence_points = confidence * 45
    severity_points = severity_weight * 45
    factors = [
        {'rule': 'Model confidence', 'points': round(confidence_points, 1),
         'detail': f'{confidence * 100:.0f}% confidence'},
        {'rule': 'Crime severity', 'points': round(severity_points, 1),
         'detail': f'{severity.title()} severity offence'},
    ]

    score = confidence_points + severity_points
    if case.weapon_type in ('firearm', 'explosive'):
        score += 8
        factors.append({'rule': 'Weapon involved', 'points': 8,
                        'detail': case.get_weapon_type_display()})
    if case.time_of_day == 'night':
        score += 3
        factors.append({'rule': 'Night incident', 'points': 3,
                        'detail': 'Occurred during the night'})
    if hotspot_risk >= 70:
        score += 8
        factors.append({'rule': 'Hotspot area', 'points': 8,
                        'detail': f'Hotspot risk score {hotspot_risk}'})
    if repeat_probability >= 0.6:
        score += 7
        factors.append({'rule': 'Repeat suspect', 'points': 7,
                        'detail': f'{repeat_probability * 100:.0f}% repeat-offender likelihood'})
    if linked_cases >= 2:
        score += 5
        factors.append({'rule': 'Linked series', 'points': 5,
                        'detail': f'{linked_cases} similar cases found'})

    score = int(max(0, min(100, round(score))))
    if score >= 78:
        priority, level = 'urgent', 'critical'
    elif score >= 58:
        priority, level = 'priority', 'high'
    else:
        priority, level = 'routine', 'medium'

    return {
        'score': score,
        'priority': priority,
        'level': level,
        'recipient_role': RECIPIENT_BY_LEVEL.get(level, 'district_commander'),
        'factors': factors,
        'message': compose_message(case, score, priority, confidence),
    }


def compose_message(case, score: int, priority: str, confidence: float) -> str:
    district = case.district.name if case.district_id else 'Unknown district'
    category = case.category.name if case.category_id else 'Crime'
    text = (
        f"{priority.upper()} {score}: {category} at {district}. "
        f"Case {case.case_number}. Confidence {confidence * 100:.0f}%."
    )
    return text[:160]
