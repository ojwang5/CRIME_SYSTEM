"""CID brief drafting.

A local small language model can be used when one is configured. The
template writer is the default so that every station can produce a complete
brief without internet access or a GPU.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from django.conf import settings
from django.utils import timezone

from ai_engine.models import CaseLinkSuggestion, CasePrediction, CIDBrief, PredictionExplanation


def _fmt_date(value):
    return value.strftime('%d %B %Y') if value else 'Not recorded'


def _fmt_time(value):
    return value.strftime('%H:%M') if value else 'Not recorded'


def _latest_prediction(case):
    return CasePrediction.objects.filter(case=case).select_related(
        'predicted_category'
    ).order_by('-created_at', '-pk').first()


def _latest_shap(case):
    return PredictionExplanation.objects.filter(
        case=case, method='shap'
    ).order_by('-created_at', '-pk').first()


def _latest_lime(case):
    return PredictionExplanation.objects.filter(
        case=case, method='lime'
    ).order_by('-created_at', '-pk').first()


def _links(case):
    return CaseLinkSuggestion.objects.filter(
        case_a=case,
    ).select_related('case_b', 'case_b__category') | CaseLinkSuggestion.objects.filter(
        case_b=case,
    ).select_related('case_a', 'case_a__category')


def _context(case) -> dict:
    prediction = _latest_prediction(case)
    shap = _latest_shap(case)
    lime = _latest_lime(case)
    links = list(_links(case).order_by('-score')[:4])
    risk = getattr(case, 'risk_score', None)
    factors = ', '.join(
        f"{item.get('label', item.get('feature', ''))} ({item.get('display_value', item.get('value', ''))})"
        for item in (shap.top_features[:4] if shap else [])
    ) or 'No feature breakdown recorded'
    link_text = '; '.join(
        f"{link.case_b.case_number if link.case_a_id == case.pk else link.case_a.case_number} "
        f"({link.score}% match)"
        for link in links
    ) or 'No linked cases above the review threshold'
    return {
        'prediction': prediction,
        'predicted_type': prediction.predicted_category.name if prediction and prediction.predicted_category else 'Not assessed',
        'confidence': prediction.confidence if prediction else 0,
        'shap': shap,
        'lime': lime,
        'links': links,
        'link_text': link_text,
        'factors': factors,
        'risk': risk,
    }


def _template_brief(case, context, author) -> str:
    district = case.district.name if case.district_id else 'Not recorded'
    region = case.region.name if case.region_id else 'Not recorded'
    station = case.station.name if case.station_id else 'Not recorded'
    category = case.category.name if case.category_id else 'Not recorded'
    officer = author.get_full_name() if author else (case.investigating_officer or 'Investigating Officer')
    rank = author.rank if author and author.rank else (case.investigating_officer_rank or '')
    evidence_count = case.evidence.count()
    links = context['link_text']
    confidence = context['confidence'] * 100
    lime_reasons = context['lime'].narrative if context['lime'] else 'No local explanation recorded.'

    return f"""UGANDA POLICE FORCE
CRIMINAL INVESTIGATIONS DIRECTORATE
CONFIDENTIAL CASE BRIEF

Reference: {case.case_number}
Date prepared: {timezone.localtime().strftime('%d %B %Y, %H:%M')}
Station: {station}
District / Region: {district} / {region}
Offence: {category}
Case status: {case.get_status_display()}

1. PARTICULARS OF THE CASE
The case was reported on {_fmt_date(case.date_reported)} and is recorded as having occurred on {_fmt_date(case.date_occurred)} at approximately {_fmt_time(case.time_occurred)}. The incident was registered at {station} under reference {case.case_number}. The offence is classified as {category} with {case.get_weapon_type_display().lower()} involved.

2. CIRCUMSTANCES
{case.narrative.strip() or 'The complainant reported the matter to the station and a statement was recorded. Scene attendance and witness statements are on file.'}

The incident location is described as {case.village or 'the reported locality'}{', ' + case.parish if case.parish else ''}{', ' + case.sub_county if case.sub_county else ''}, in {district} district. The scene coordinates are {case.latitude if case.latitude is not None else 'not captured'} and {case.longitude if case.longitude is not None else 'not captured'}.

3. VICTIM AND SUSPECT
Victim: {case.victim_name or 'Particulars not recorded'}, {case.get_victim_gender_display().lower()}, aged {case.victim_age or 'not recorded'}.
Suspect: {case.suspect_name or 'Not yet identified'}{', ' + case.suspect_description if case.suspect_description else ''}. The suspect {'is in custody' if case.suspect_arrested else 'has not been arrested'}.

4. EVIDENCE AND EXHIBITS
{evidence_count} exhibit(s) or evidence item(s) are attached to the file. {('Property loss is recorded as ' + case.property_lost + '.') if case.property_lost else 'No property loss has been quantified.'} The file should be checked for witness statements, scene photographs, medical reports where applicable, and any recovered weapon.

5. INTELLIGENCE ASSESSMENT
The offence-type assessment indicates {context['predicted_type']} at {confidence:.0f}% confidence. The principal factors were: {context['factors']}.
Local explanation: {lime_reasons}
Linkage review: {links}.
District risk score: {context['risk'] or 'not scored'}.

6. RECOMMENDED ACTION
{'The suspect should be produced before court and the file forwarded to the Resident State Attorney.' if case.suspect_arrested else 'Efforts should be made to trace and arrest the suspect. A statement should be obtained from the complainant and any witnesses.'}
The investigating officer should verify the linked cases, obtain forensic examination where exhibits exist, and update the case status after each significant step. The station should consider increased patrol coverage in the affected area during the identified peak hours.

7. INVESTIGATING OFFICER
{rank + ' ' if rank else ''}{officer}
{station}

This brief was prepared from the case record on file. It should be read together with the original statements and exhibits.
"""


def _llm_brief(case, context) -> str | None:
    if not settings.INTELLIGENCE_LLM_PROVIDER:
        return None
    if settings.INTELLIGENCE_LLM_PROVIDER.lower() not in ('ollama', 'local'):
        return None

    prompt = f"""You are a CID report writer for the Uganda Police Force. Write a complete, factual police brief in British English using only the facts below. Use numbered headings and a professional, human tone. Do not invent names, dates or evidence. Keep it between 450 and 700 words.

Case number: {case.case_number}
Offence: {case.category.name if case.category_id else 'Not recorded'}
Station: {case.station.name if case.station_id else 'Not recorded'}
District: {case.district.name if case.district_id else 'Not recorded'}
Reported: {_fmt_date(case.date_reported)}
Occurred: {_fmt_date(case.date_occurred)} at {_fmt_time(case.time_occurred)}
Weapon: {case.get_weapon_type_display()}
Victim: {case.victim_name or 'Not recorded'}, age {case.victim_age or 'not recorded'}
Suspect: {case.suspect_name or 'Not identified'}
Suspect in custody: {'yes' if case.suspect_arrested else 'no'}
Narrative: {case.narrative or 'No narrative recorded'}
Property: {case.property_lost or 'none recorded'}
Assessment: {context['predicted_type']} ({context['confidence'] * 100:.0f}% confidence)
Factors: {context['factors']}
Linked cases: {context['link_text']}

Return the brief only, with no preamble."""
    payload = json.dumps({
        'model': settings.INTELLIGENCE_LLM_MODEL,
        'prompt': prompt,
        'stream': False,
        'options': {'temperature': 0.2, 'num_predict': 900},
    }).encode('utf-8')
    request = urllib.request.Request(
        f"{settings.INTELLIGENCE_LLM_URL.rstrip('/')}/api/generate",
        data=payload,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=settings.INTELLIGENCE_LLM_TIMEOUT) as response:
            body = json.loads(response.read().decode('utf-8'))
        text = (body.get('response') or '').strip()
        if len(text) > 250:
            return text
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    return None


def generate_brief(case, author=None, use_llm=True) -> CIDBrief:
    context = _context(case)
    body = _llm_brief(case, context) if use_llm else None
    model_name = settings.INTELLIGENCE_LLM_MODEL if body else 'CID brief writer (station template)'
    if not body:
        body = _template_brief(case, context, author)

    title = f"CID brief — {case.case_number} — {case.category.name if case.category_id else 'Crime'}"
    brief = CIDBrief.objects.create(
        case=case,
        title=title,
        body=body,
        model_name=model_name,
        generated_by=author,
    )
    return brief
