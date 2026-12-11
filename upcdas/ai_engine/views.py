"""Screens and JSON endpoints for the crime intelligence workspace."""
from __future__ import annotations

import hashlib
import hmac
import json
from collections import Counter, OrderedDict

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from ai_engine.ml import sms
from ai_engine.ml.crime_type import MODEL_NAME as CASE_MODEL_NAME
from ai_engine.ml.features import DAY_NAMES, SEVERITY_WEIGHT
from ai_engine.models import (
    Alert, CaseLinkSuggestion, CasePrediction, ChatConversation, ChatMessage,
    ChatParticipant, CIDBrief, Hotspot, MLModel, Offender, PatrolPlan,
    PredictionExplanation,
)
from ai_engine.services import assistant as assistant_service
from ai_engine.services import intelligence
from ai_engine.services.chat import scoped_chat_users
from ai_engine.services.sms_delivery import (
    SMSDeliveryError, apply_delivery_callback, send_alert_sms as dispatch_alert_sms,
)
from ai_engine.services.scoping import has_intelligence_section, scoped_cases
from core.models import District, Region
from crimes.models import CrimeCase, CrimeCategory

LEVEL_COLORS = {'low': '#10b981', 'medium': '#f59e0b', 'high': '#ef4444', 'critical': '#7f1d1d'}
PRIORITY_COLORS = {'routine': '#64748b', 'priority': '#f59e0b', 'urgent': '#dc2626'}
STATUS_COLORS = {'pending': '#f59e0b', 'confirmed': '#10b981', 'rejected': '#94a3b8', 'more_info': '#0ea5e9'}


def _guard(user, *sections):
    """Allow the signed-in officer into an intelligence module.

    With no section argument the officer only needs at least one module enabled.
    """
    return has_intelligence_section(user, *sections)


def _deny(request):
    messages.error(request, 'You do not have access to that intelligence module.')
    return redirect('analytics:dashboard')


def _hotspot_qs(user):
    qs = Hotspot.objects.select_related('region', 'district', 'predicted_category')
    if user.is_regional:
        return qs.filter(region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return (
            qs.filter(district_id=user.station.district_id)
            if user.station_id else qs.none()
        )
    return qs


def _plan_qs(user):
    qs = PatrolPlan.objects.select_related('district', 'district__region', 'expected_category')
    if user.is_regional:
        return qs.filter(district__region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return (
            qs.filter(district_id=user.station.district_id)
            if user.station_id else qs.none()
        )
    return qs


def _offender_qs(user):
    qs = Offender.objects.select_related('district')
    if user.is_regional:
        return qs.filter(district__region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return (
            qs.filter(district_id=user.station.district_id)
            if user.station_id else qs.none()
        )
    return qs


def _link_qs(user):
    cases = scoped_cases(user)
    return CaseLinkSuggestion.objects.filter(
        Q(case_a__in=cases) | Q(case_b__in=cases)
    ).select_related(
        'case_a', 'case_a__category', 'case_a__district',
        'case_b', 'case_b__category', 'case_b__district', 'reviewer',
    )


def _alert_qs(user):
    cases = scoped_cases(user)
    hotspots = _hotspot_qs(user)
    return Alert.objects.filter(
        Q(case__in=cases) | Q(hotspot__in=hotspots)
    ).select_related('case', 'case__category', 'case__district', 'case__region', 'hotspot')


def _latest_predictions(case_ids=None):
    qs = CasePrediction.objects.select_related('predicted_category')
    if case_ids is not None:
        qs = qs.filter(case_id__in=case_ids)
    latest = {}
    for prediction in qs.order_by('created_at', 'pk'):
        latest[prediction.case_id] = prediction
    return latest


def _confidence_band(value: float) -> str:
    if value >= 0.62:
        return 'high'
    if value >= 0.42:
        return 'medium'
    return 'low'


def _prediction_payload(prediction):
    return {
        'category': prediction.predicted_category.name if prediction and prediction.predicted_category else None,
        'confidence': round(prediction.confidence * 100, 1) if prediction else 0,
        'band': _confidence_band(prediction.confidence) if prediction else 'low',
        'probabilities': prediction.probabilities if prediction else [],
    }


# ── Overview ─────────────────────────────────────────────────────────────────
@login_required
def overview(request):
    if not _guard(request.user, 'overview'):
        return _deny(request)

    user = request.user
    cases = scoped_cases(user)
    case_total = cases.count()
    predictions = _latest_predictions(list(cases.values_list('pk', flat=True)))
    hotspots = list(_hotspot_qs(user).order_by('-risk_score', '-predicted_count')[:10])
    plans = list(_plan_qs(user).order_by('day_of_week', 'hour_start', '-confidence')[:12])
    for plan in plans:
        plan.day_label = DAY_NAMES[plan.day_of_week] if 0 <= plan.day_of_week < 7 else ''
    links = _link_qs(user).filter(status='pending')
    offender_qs = _offender_qs(user)
    alerts = _alert_qs(user).filter(status='pending')

    confidence_values = [prediction.confidence for prediction in predictions.values()]
    scored = len(predictions)
    strong = sum(1 for value in confidence_values if value >= 0.6)
    high_risk_cases = [
        (case, predictions.get(case.pk)) for case in cases.filter(
            category__severity__in=['high', 'critical']
        ).order_by('-date_reported')[:80]
    ]
    high_risk_cases = [
        (case, prediction) for case, prediction in high_risk_cases
        if prediction and prediction.confidence >= 0.45
    ][:8]
    for _, prediction in high_risk_cases:
        prediction.percent = round(prediction.confidence * 100)

    category_counts = Counter(
        prediction.predicted_category.name
        for prediction in predictions.values() if prediction.predicted_category_id
    )
    hotspot_levels = Counter(hotspot.risk_level for hotspot in _hotspot_qs(user))
    plan_days = Counter(plan.day_of_week for plan in _plan_qs(user))

    labels = {
        'case_type': CASE_MODEL_NAME,
        'hotspot': 'hotspot_regressor',
        'patrol': 'patrol_timing',
        'linkage': 'case_linkage',
        'offender': 'repeat_offender',
    }
    friendly_names = {
        'crime_type_ensemble': 'Offence-type ensemble',
        'hotspot_regressor': 'Hotspot forecast',
        'patrol_timing': 'Patrol timing',
        'case_linkage': 'Case linkage',
        'repeat_offender': 'Repeat-offender risk',
    }

    model_rows = []
    for model in MLModel.objects.filter(is_active=True).order_by('name'):
        metrics = model.metrics or {}
        primary = metrics.get('accuracy') or metrics.get('macro_f1') or metrics.get('roc_auc')
        if primary is None:
            primary = metrics.get('mae')
        model_rows.append({
            'name': model.name,
            'label': friendly_names.get(model.name, model.name.replace('_', ' ').title()),
            'version': model.version,
            'trained_at': model.trained_at,
            'accuracy': round(primary * 100, 1) if primary is not None and primary <= 1 else primary,
            'is_percentage': primary is not None and primary <= 1,
            'metrics': metrics,
        })

    return render(request, 'intelligence/overview.html', {
        'case_total': case_total,
        'scored_cases': scored,
        'strong_assessments': strong,
        'hotspot_count': _hotspot_qs(user).count(),
        'critical_hotspots': _hotspot_qs(user).filter(risk_level__in=['high', 'critical']).count(),
        'plan_count': _plan_qs(user).count(),
        'link_count': links.count(),
        'strong_links': links.filter(score__gte=70).count(),
        'offender_count': offender_qs.count(),
        'repeat_count': offender_qs.filter(risk_level__in=['high', 'critical']).count(),
        'alert_count': alerts.count(),
        'urgent_alerts': alerts.filter(priority='urgent').count(),
        'hotspots': hotspots[:6],
        'plans': plans,
        'queued_alerts': alerts[:7],
        'high_risk_cases': high_risk_cases,
        'model_rows': model_rows,
        'model_labels': labels,
        'has_models': bool(model_rows),
        'category_chart': json.dumps({
            'labels': [name for name, _ in category_counts.most_common(8)],
            'values': [value for _, value in category_counts.most_common(8)],
        }),
        'hotspot_chart': json.dumps({
            'labels': ['Low', 'Medium', 'High', 'Critical'],
            'values': [hotspot_levels.get(level, 0) for level in ('low', 'medium', 'high', 'critical')],
        }),
        'day_chart': json.dumps({
            'labels': [DAY_NAMES[day] for day in range(7)],
            'values': [plan_days.get(day, 0) for day in range(7)],
        }),
        'confidence_chart': json.dumps({
            'labels': ['High', 'Medium', 'Low'],
            'values': [
                sum(1 for value in confidence_values if value >= 0.62),
                sum(1 for value in confidence_values if 0.42 <= value < 0.62),
                sum(1 for value in confidence_values if value < 0.42),
            ],
        }),
    })


# ── Cases ────────────────────────────────────────────────────────────────────
@login_required
def case_list(request):
    if not _guard(request.user, 'cases'):
        return _deny(request)

    user = request.user
    qs = scoped_cases(user).select_related('category', 'offence', 'district', 'region', 'station')
    query = request.GET.get('q', '').strip()
    category_id = request.GET.get('category', '')
    district_id = request.GET.get('district', '')
    band = request.GET.get('band', '')

    if query:
        qs = qs.filter(
            Q(case_number__icontains=query) | Q(victim_name__icontains=query)
            | Q(suspect_name__icontains=query) | Q(narrative__icontains=query)
        )
    if category_id:
        qs = qs.filter(category_id=category_id)
    if district_id:
        qs = qs.filter(district_id=district_id)

    qs = qs.order_by('-date_reported', '-pk')
    paginator = Paginator(qs, 20)
    page = paginator.get_page(request.GET.get('page'))

    prediction_map = _latest_predictions([case.pk for case in page.object_list])
    rows = []
    for case in page.object_list:
        prediction = prediction_map.get(case.pk)
        value = prediction.confidence if prediction else 0
        if band == 'high' and value < 0.62:
            continue
        if band == 'medium' and not (0.42 <= value < 0.62):
            continue
        if band == 'low' and value >= 0.42:
            continue
        if band == 'none' and prediction is not None:
            continue
        case.prediction = prediction
        if prediction:
            prediction.percent = round(prediction.confidence * 100)
        rows.append(case)

    districts = District.objects.all()
    if user.is_regional:
        districts = districts.filter(region_id=user.region_id) if user.region_id else districts.none()
    elif user.is_district:
        districts = districts.filter(pk=user.district_id) if user.district_id else districts.none()
    elif user.is_station_registrar:
        districts = (
            districts.filter(pk=user.station.district_id)
            if user.station_id else districts.none()
        )

    return render(request, 'intelligence/case_list.html', {
        'page_obj': page,
        'cases': rows,
        'query': query,
        'categories': CrimeCategory.objects.filter(is_active=True),
        'districts': districts,
        'selected_category': category_id,
        'selected_district': district_id,
        'selected_band': band,
        'total_count': qs.count(),
        'scored_count': len(prediction_map),
    })


@login_required
def case_detail(request, pk):
    if not _guard(request.user, 'cases'):
        return _deny(request)

    user = request.user
    case = get_object_or_404(
        scoped_cases(user).select_related('category', 'offence', 'district', 'region', 'station'),
        pk=pk,
    )

    prediction = CasePrediction.objects.filter(case=case).select_related('predicted_category').order_by('-created_at', '-pk').first()
    shap_row = PredictionExplanation.objects.filter(case=case, method='shap').order_by('-created_at', '-pk').first()
    lime_row = PredictionExplanation.objects.filter(case=case, method='lime').order_by('-created_at', '-pk').first()

    if prediction is None:
        prediction = intelligence.predict_one(case)
    if prediction is not None and (shap_row is None or lime_row is None):
        try:
            explained = intelligence.explain_case(case)
            shap_row = explained['shap']
            lime_row = explained['lime']
        except Exception:
            messages.warning(request, 'The explanation layer could not be completed for this case.')

    links = _link_qs(user).filter(Q(case_a=case) | Q(case_b=case)).order_by('-score')[:8]
    briefs = CIDBrief.objects.filter(case=case).select_related('generated_by')[:5]

    offender = Offender.objects.filter(full_name__iexact=(case.suspect_name or '').strip()).first()
    hotspot_risk = 0
    if case.district_id:
        scores = list(_hotspot_qs(user).filter(district_id=case.district_id).values_list('risk_score', flat=True))
        hotspot_risk = max(scores) if scores else 0
    sms_result = sms.prioritise(
        case,
        confidence=prediction.confidence if prediction else 0,
        hotspot_risk=hotspot_risk,
        repeat_probability=offender.risk_probability if offender else 0,
        linked_cases=links.count(),
    )

    probabilities = prediction.probabilities if prediction else []
    shap_features = shap_row.top_features if shap_row else []
    lime_features = lime_row.top_features if lime_row else []
    shap_chart = json.dumps({
        'labels': [item.get('label') or item.get('feature') for item in shap_features[:7]],
        'values': [item.get('contribution', 0) for item in shap_features[:7]],
        'display': [item.get('display_value', '') for item in shap_features[:7]],
    })

    return render(request, 'intelligence/case_detail.html', {
        'case': case,
        'prediction': prediction,
        'confidence_percent': round(prediction.confidence * 100) if prediction else 0,
        'probabilities': probabilities,
        'shap': shap_row,
        'lime': lime_row,
        'shap_features': shap_features,
        'lime_features': lime_features,
        'shap_chart': shap_chart,
        'links': links,
        'briefs': briefs,
        'offender': offender,
        'sms_result': sms_result,
        'hotspot_risk': hotspot_risk,
        'confidence_band': _confidence_band(prediction.confidence) if prediction else 'low',
    })


@login_required
@require_POST
def generate_brief(request, pk):
    if not _guard(request.user, 'cases'):
        return _deny(request)
    case = get_object_or_404(scoped_cases(request.user), pk=pk)
    try:
        brief = intelligence_brief(case, request.user)
        messages.success(request, f'CID brief generated for {case.case_number}.')
        return redirect('intelligence:brief_detail', pk=brief.pk)
    except Exception as exc:
        messages.error(request, f'The brief could not be generated: {exc}')
        return redirect('intelligence:case_detail', pk=case.pk)


def intelligence_brief(case, author):
    from ai_engine.services.briefs import generate_brief as build
    return build(case, author=author)


@login_required
def brief_detail(request, pk):
    if not _guard(request.user, 'cases'):
        return _deny(request)
    brief = get_object_or_404(
        CIDBrief.objects.select_related('case', 'case__category', 'generated_by'), pk=pk,
    )
    if not scoped_cases(request.user).filter(pk=brief.case_id).exists():
        messages.error(request, 'That brief belongs to a case outside your area.')
        return redirect('intelligence:overview')
    return render(request, 'intelligence/brief_detail.html', {'brief': brief})


# ── Case linkage ─────────────────────────────────────────────────────────────
@login_required
def case_linker(request):
    if not _guard(request.user, 'links'):
        return _deny(request)

    qs = _link_qs(request.user)
    status = request.GET.get('status', 'pending')
    strength = request.GET.get('strength', '')
    query = request.GET.get('q', '').strip()

    if status:
        qs = qs.filter(status=status)
    if strength == 'strong':
        qs = qs.filter(score__gte=85)
    elif strength == 'likely':
        qs = qs.filter(score__gte=70, score__lt=85)
    elif strength == 'possible':
        qs = qs.filter(score__gte=55, score__lt=70)
    if query:
        qs = qs.filter(
            Q(case_a__case_number__icontains=query)
            | Q(case_b__case_number__icontains=query)
            | Q(case_a__suspect_name__icontains=query)
            | Q(case_b__suspect_name__icontains=query)
        )

    qs = qs.order_by('-score', '-created_at')
    paginator = Paginator(qs, 15)
    page = paginator.get_page(request.GET.get('page'))
    all_links = _link_qs(request.user)
    stats = {
        'total': all_links.count(),
        'pending': all_links.filter(status='pending').count(),
        'confirmed': all_links.filter(status='confirmed').count(),
        'strong': all_links.filter(score__gte=85).count(),
        'gangs': all_links.filter(same_gang=True).count(),
    }
    return render(request, 'intelligence/links.html', {
        'page_obj': page,
        'links': page.object_list,
        'stats': stats,
        'selected_status': status,
        'selected_strength': strength,
        'query': query,
    })


@login_required
@require_POST
def review_link(request, pk):
    if not _guard(request.user, 'links'):
        return _deny(request)
    link = get_object_or_404(_link_qs(request.user), pk=pk)
    decision = request.POST.get('decision')
    mapping = {'confirm': 'confirmed', 'reject': 'rejected', 'more_info': 'more_info'}
    if decision not in mapping:
        messages.error(request, 'Unknown review decision.')
        return redirect('intelligence:links')
    link.status = mapping[decision]
    link.reviewer = request.user
    link.reason = request.POST.get('reason', '').strip()
    link.reviewed_at = timezone.now()
    link.save(update_fields=['status', 'reviewer', 'reason', 'reviewed_at'])
    messages.success(request, f'Link review saved as {link.get_status_display().lower()}.')
    return redirect('intelligence:links')


# ── Patrol planner ───────────────────────────────────────────────────────────
@login_required
def patrol_planner(request):
    if not _guard(request.user, 'patrol'):
        return _deny(request)

    qs = _plan_qs(request.user)
    day = request.GET.get('day', '')
    priority = request.GET.get('priority', '')
    if day not in ('', None):
        qs = qs.filter(day_of_week=day)
    if priority:
        qs = qs.filter(priority=priority)
    qs = qs.order_by('day_of_week', 'hour_start', '-confidence')

    plans = list(qs)
    for plan in plans:
        plan.day_label = DAY_NAMES[plan.day_of_week] if 0 <= plan.day_of_week < 7 else ''
    grouped = OrderedDict()
    for plan in plans:
        grouped.setdefault(plan.day_label, []).append(plan)

    map_plans = [
        {
            'id': plan.pk,
            'district': plan.district.name,
            'region': plan.district.region.name,
            'day': DAY_NAMES[plan.day_of_week] if 0 <= plan.day_of_week < 7 else '',
            'window': f'{plan.hour_start:02d}:00–{plan.hour_end:02d}:59',
            'priority': plan.priority,
            'category': plan.expected_category.name if plan.expected_category_id else '',
            'confidence': round(plan.confidence, 1),
            'expected': round(plan.expected_cases, 1),
            'latitude': plan.latitude,
            'longitude': plan.longitude,
            'rationale': plan.rationale,
        }
        for plan in plans if plan.latitude is not None and plan.longitude is not None
    ]

    stats = {
        'total': _plan_qs(request.user).count(),
        'high': _plan_qs(request.user).filter(priority='high').count(),
        'districts': _plan_qs(request.user).values('district_id').distinct().count(),
        'evening': _plan_qs(request.user).filter(hour_start__gte=16).count(),
    }

    # Area scope for the map: restrict to the officer's assigned region/district.
    user = request.user
    assigned_region = ''
    assigned_district = ''
    if user.is_regional and user.region_id:
        assigned_region = user.region.name
    elif user.is_district and user.district_id:
        assigned_district = user.district.name
        assigned_region = user.district.region.name if user.district.region_id else ''
    elif user.is_station_registrar and user.station_id:
        assigned_district = user.station.district.name if user.station.district_id else ''
        assigned_region = user.station.region.name if user.station.region_id else ''

    if user.is_super_admin or user.is_national:
        regions = Region.objects.all()
        districts = District.objects.select_related('region').all()
    elif user.is_regional:
        regions = Region.objects.filter(pk=user.region_id)
        districts = District.objects.filter(region_id=user.region_id).select_related('region')
    elif user.is_district:
        regions = Region.objects.filter(districts__pk=user.district_id)
        districts = District.objects.filter(pk=user.district_id).select_related('region')
    else:
        regions = Region.objects.none()
        districts = District.objects.filter(pk=user.station.district_id) if (user.station_id and user.station.district_id) else District.objects.none()

    user_scope = {
        'role': getattr(user, 'role', ''),
        'is_national': bool(user.is_super_admin or user.is_national),
        'region': assigned_region,
        'district': assigned_district,
        'station': user.station.name if (user.is_station_registrar and user.station_id) else '',
        'station_lat': float(user.station.latitude) if (user.is_station_registrar and user.station_id and user.station.latitude is not None) else None,
        'station_lon': float(user.station.longitude) if (user.is_station_registrar and user.station_id and user.station.longitude is not None) else None,
    }

    return render(request, 'intelligence/patrol.html', {
        'grouped_plans': grouped,
        'plans': plans,
        'all_plans': plans,
        'stats': stats,
        'selected_day': day,
        'selected_priority': priority,
        'day_names': DAY_NAMES,
        'plans_json': json.dumps(map_plans),
        'regions': regions,
        'districts': districts,
        'user_scope_json': json.dumps(user_scope, default=str),
    })


# ── Offenders ────────────────────────────────────────────────────────────────
@login_required
def offenders(request):
    if not _guard(request.user, 'offenders'):
        return _deny(request)

    qs = _offender_qs(request.user)
    level = request.GET.get('level', '')
    query = request.GET.get('q', '').strip()
    if level:
        qs = qs.filter(risk_level=level)
    if query:
        qs = qs.filter(
            Q(full_name__icontains=query) | Q(aliases__icontains=query)
            | Q(district__name__icontains=query)
        )
    qs = qs.order_by('-risk_probability', '-repeat_offender_count', 'full_name')

    all_offenders = _offender_qs(request.user)
    stats = {
        'total': all_offenders.count(),
        'repeat': all_offenders.filter(repeat_offender_count__gte=1).count(),
        'wanted': all_offenders.filter(wanted=True).count(),
        'critical': all_offenders.filter(risk_level='critical').count(),
    }
    paginator = Paginator(qs, 20)
    page = paginator.get_page(request.GET.get('page'))
    return render(request, 'intelligence/offenders.html', {
        'page_obj': page,
        'offenders': page.object_list,
        'stats': stats,
        'selected_level': level,
        'query': query,
    })


@login_required
def offender_detail(request, pk):
    if not _guard(request.user, 'offenders'):
        return _deny(request)
    offender = get_object_or_404(_offender_qs(request.user), pk=pk)
    cases = offender.prior_cases.select_related(
        'category', 'offence', 'district',
    ).order_by('-date_reported')
    return render(request, 'intelligence/offender_detail.html', {
        'offender': offender,
        'cases': cases,
        'factors': offender.risk_factors or [],
    })


# ── Alerts ───────────────────────────────────────────────────────────────────
@login_required
def alerts(request):
    if not _guard(request.user, 'alerts'):
        return _deny(request)

    qs = _alert_qs(request.user)
    priority = request.GET.get('priority', '')
    status = request.GET.get('status', 'pending')
    if priority:
        qs = qs.filter(priority=priority)
    if status:
        qs = qs.filter(status=status)
    qs = qs.prefetch_related('sms_logs').order_by('-priority_score', '-created_at')

    all_alerts = _alert_qs(request.user)
    stats = {
        'pending': all_alerts.filter(status='pending').count(),
        'urgent': all_alerts.filter(priority='urgent', status='pending').count(),
        'priority': all_alerts.filter(priority='priority', status='pending').count(),
        'acknowledged': all_alerts.filter(status='acknowledged').count(),
    }
    paginator = Paginator(qs, 20)
    page = paginator.get_page(request.GET.get('page'))
    return render(request, 'intelligence/alerts.html', {
        'page_obj': page,
        'alerts': page.object_list,
        'stats': stats,
        'selected_priority': priority,
        'selected_status': status,
        'priority_colors': PRIORITY_COLORS,
    })


@login_required
@require_POST
def acknowledge_alert(request, pk):
    if not _guard(request.user, 'alerts'):
        return _deny(request)
    alert = get_object_or_404(_alert_qs(request.user), pk=pk)
    alert.status = 'acknowledged'
    alert.acknowledged_by = request.user
    alert.acknowledged_at = timezone.now()
    alert.save(update_fields=['status', 'acknowledged_by', 'acknowledged_at'])
    messages.success(request, 'Alert acknowledged. The duty desk has been updated.')
    return redirect(request.META.get('HTTP_REFERER') or 'intelligence:alerts')


@login_required
@require_POST
def send_alert_sms(request, pk):
    if not _guard(request.user, 'alerts'):
        return _deny(request)
    if not (request.user.is_super_admin or request.user.is_national):
        messages.error(request, 'Only national administrators can send SMS alerts.')
        return redirect('intelligence:alerts')
    alert = get_object_or_404(_alert_qs(request.user), pk=pk)
    try:
        result = dispatch_alert_sms(alert)
    except SMSDeliveryError as exc:
        messages.error(request, str(exc))
        return redirect('intelligence:alerts')

    if result['failed']:
        messages.warning(
            request,
            f"SMS dispatch completed: {result['sent']} accepted, "
            f"{result['failed']} failed, {result['skipped']} skipped. Check SMS logs.",
        )
    elif result['sandbox']:
        messages.info(
            request,
            f"YoolaSMS sandbox accepted {result['sent']} test message(s); no SMS was delivered or charged.",
        )
    elif result['sent']:
        messages.success(
            request,
            f"SMS alert accepted by YoolaSMS for {result['sent']} recipient(s); delivery status will update by callback.",
        )
    else:
        messages.info(request, f"No new SMS sent; {result['skipped']} recipient(s) were already notified.")
    return redirect('intelligence:alerts')


@csrf_exempt
@require_POST
def yoolasms_delivery_callback(request):
    secret = str(getattr(settings, 'YOOLASMS_CALLBACK_SECRET', '') or '').strip()
    if not secret:
        return JsonResponse({'error': 'callback-not-configured'}, status=503)

    supplied_signature = request.headers.get('X-YoolaSMS-Signature', '')
    expected_signature = hmac.new(
        secret.encode('utf-8'), request.body, hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(
        expected_signature.encode('ascii'), supplied_signature.encode('utf-8'),
    ):
        return JsonResponse({'error': 'invalid-signature'}, status=401)

    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({'error': 'invalid-json'}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({'error': 'invalid-payload'}, status=400)
    if payload.get('event') == 'sms_test':
        return JsonResponse({'ok': True})
    if payload.get('event') != 'sms_delivery':
        return JsonResponse({'error': 'unsupported-event'}, status=400)
    if not apply_delivery_callback(payload):
        return JsonResponse({'error': 'sms-log-not-found'}, status=404)
    return JsonResponse({'ok': True})


# ── Map layer feed ───────────────────────────────────────────────────────────
@login_required
def map_layers(request):
    if not _guard(request.user, 'overview', 'patrol'):
        return JsonResponse({'error': 'forbidden'}, status=403)
    hotspots = _hotspot_qs(request.user).order_by('-risk_score')[:40]
    plans = _plan_qs(request.user).filter(priority__in=['high', 'medium'])[:60]
    return JsonResponse({
        'hotspots': [
            {
                'id': hotspot.pk,
                'lat': hotspot.center_lat,
                'lon': hotspot.center_lon,
                'radius': hotspot.radius_km,
                'risk': hotspot.risk_score,
                'level': hotspot.risk_level,
                'category': hotspot.predicted_category.name if hotspot.predicted_category_id else '',
                'district': hotspot.district.name if hotspot.district_id else '',
                'region': hotspot.region.name,
                'predicted': round(hotspot.predicted_count, 1),
                'confidence': round(hotspot.confidence, 1),
                'window': hotspot.patrol_window,
                'trend': hotspot.trend,
                'factors': hotspot.top_factors,
            }
            for hotspot in hotspots if hotspot.center_lat is not None and hotspot.center_lon is not None
        ],
        'plans': [
            {
                'id': plan.pk,
                'lat': plan.latitude,
                'lon': plan.longitude,
                'district': plan.district.name,
                'day': DAY_NAMES[plan.day_of_week] if 0 <= plan.day_of_week < 7 else '',
                'window': f'{plan.hour_start:02d}:00–{plan.hour_end:02d}:59',
                'priority': plan.priority,
                'category': plan.expected_category.name if plan.expected_category_id else '',
                'confidence': round(plan.confidence, 1),
            }
            for plan in plans if plan.latitude is not None and plan.longitude is not None
        ],
    })


# ── Inquiry assistant ────────────────────────────────────────────────────────
@login_required
@require_POST
def assistant_reply(request):
    """Answer an officer's question from the records they are allowed to see."""
    if not _guard(request.user, 'assistant'):
        return JsonResponse({'error': 'forbidden'}, status=403)
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (UnicodeDecodeError, ValueError, TypeError):
        return JsonResponse({'error': 'invalid-json'}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({'error': 'invalid-payload'}, status=400)

    question = str(payload.get('message', ''))[:600]
    result = assistant_service.answer(question, request.user)
    result['question'] = question
    return JsonResponse(result)


def _chat_payload(request):
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (UnicodeDecodeError, ValueError, TypeError):
        return None, JsonResponse({'error': 'invalid-json'}, status=400)
    if not isinstance(payload, dict):
        return None, JsonResponse({'error': 'invalid-payload'}, status=400)
    return payload, None


def _chat_label(conversation, user):
    if conversation.kind == 'group':
        return conversation.name
    recipient = conversation.participants.exclude(pk=user.pk).first()
    if not recipient:
        return 'Direct message'
    return recipient.get_full_name() or recipient.username


@login_required
def chat_portal(request):
    """Render AI assistance and the signed-in user's scoped staff conversations."""
    if not _guard(request.user, 'chat'):
        return _deny(request)
    contacts = scoped_chat_users(request.user).select_related(
        'region', 'district', 'station',
    )
    contact_options = []
    for contact in contacts:
        area = (
            contact.station.name if contact.station_id else
            contact.district.name if contact.district_id else
            contact.region.name if contact.region_id else ''
        )
        label = contact.get_full_name() or contact.username
        detail = ' · '.join(part for part in (contact.get_role_display(), area) if part)
        contact_options.append({
            'id': contact.pk,
            'label': f'{label} — {detail}' if detail else label,
        })

    latest_messages = ChatMessage.objects.filter(
        conversation_id=OuterRef('pk'),
    ).order_by('-sent_at', '-pk')
    rooms = ChatConversation.objects.filter(
        participants=request.user,
    ).annotate(
        last_message_body=Subquery(latest_messages.values('body')[:1]),
    ).prefetch_related('participants').order_by('-updated_at')

    room_options = []
    for room in rooms:
        label = _chat_label(room, request.user)
        room_options.append({
            'id': room.pk,
            'kind': room.kind,
            'label': label,
            'url': reverse('intelligence:chat_messages', args=[room.pk]),
            'last_message': (room.last_message_body or '')[:90],
        })

    return render(request, 'intelligence/chat.html', {
        'chat_contacts': contact_options,
        'chat_rooms': room_options,
        'chat_create_url': reverse('intelligence:chat_create'),
        'assistant_url': reverse('intelligence:assistant'),
    })


@login_required
@require_POST
def chat_create(request):
    payload, error = _chat_payload(request)
    if error:
        return error
    if not _guard(request.user, 'chat'):
        return JsonResponse({'error': 'forbidden'}, status=403)

    kind = payload.get('kind')
    if kind not in ('direct', 'group'):
        return JsonResponse({'error': 'Choose a direct message or group room.'}, status=400)

    raw_ids = payload.get('recipients')
    if not isinstance(raw_ids, list) or not raw_ids or len(raw_ids) > 50:
        return JsonResponse({'error': 'Select at least one recipient (up to 50).'}, status=400)
    try:
        recipient_ids = list(dict.fromkeys(int(value) for value in raw_ids))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Invalid recipient selection.'}, status=400)
    if request.user.pk in recipient_ids:
        return JsonResponse({'error': 'You cannot add yourself as a recipient.'}, status=400)
    if kind == 'direct' and len(recipient_ids) != 1:
        return JsonResponse({'error': 'A direct message must have one recipient.'}, status=400)

    contacts = scoped_chat_users(request.user).filter(pk__in=recipient_ids)
    recipients = list(contacts)
    if len(recipients) != len(recipient_ids):
        return JsonResponse(
            {'error': 'One or more selected users are outside your messaging scope.'},
            status=403,
        )

    room_name = ''
    if kind == 'group':
        room_name = str(payload.get('name') or '').strip()
        if not room_name or len(room_name) > 80:
            return JsonResponse({'error': 'Group names must be 1–80 characters.'}, status=400)

    with transaction.atomic():
        if kind == 'direct':
            direct_key = '-'.join(map(str, sorted([request.user.pk, recipients[0].pk])))
            conversation, created = ChatConversation.objects.get_or_create(
                direct_key=direct_key,
                defaults={'kind': 'direct', 'created_by': request.user},
            )
            if created:
                ChatParticipant.objects.bulk_create([
                    ChatParticipant(conversation=conversation, user=participant)
                    for participant in (request.user, recipients[0])
                ])
        else:
            conversation = ChatConversation.objects.create(
                kind='group', name=room_name, created_by=request.user,
            )
            ChatParticipant.objects.bulk_create([
                ChatParticipant(conversation=conversation, user=participant)
                for participant in [request.user] + recipients
            ])
            created = True

    return JsonResponse({
        'id': conversation.pk,
        'kind': conversation.kind,
        'label': _chat_label(conversation, request.user),
        'url': reverse('intelligence:chat_messages', args=[conversation.pk]),
    }, status=201 if created else 200)


@login_required
@require_http_methods(['GET', 'POST'])
def chat_messages(request, conversation_id):
    if not _guard(request.user, 'chat'):
        return JsonResponse({'error': 'forbidden'}, status=403)
    conversation = get_object_or_404(
        ChatConversation.objects.filter(participants=request.user),
        pk=conversation_id,
    )
    if request.method == 'GET':
        messages = list(
            ChatMessage.objects.filter(conversation=conversation)
            .select_related('sender')
            .order_by('-sent_at', '-pk')[:100]
        )
        messages.reverse()
        return JsonResponse({
            'messages': [
                {
                    'id': message.pk,
                    'body': message.body,
                    'sender': message.sender.get_full_name() or message.sender.username,
                    'mine': message.sender_id == request.user.pk,
                    'sent_at': message.sent_at.isoformat(),
                }
                for message in messages
            ],
        })

    payload, error = _chat_payload(request)
    if error:
        return error
    body = payload.get('message')
    if not isinstance(body, str):
        return JsonResponse({'error': 'Message text is required.'}, status=400)
    body = body.strip()
    if not body or len(body) > 4000:
        return JsonResponse({'error': 'Messages must be 1–4000 characters.'}, status=400)

    with transaction.atomic():
        message = ChatMessage.objects.create(
            conversation=conversation, sender=request.user, body=body,
        )
        ChatConversation.objects.filter(pk=conversation.pk).update(updated_at=timezone.now())
    return JsonResponse({
        'id': message.pk,
        'body': message.body,
        'sender': request.user.get_full_name() or request.user.username,
        'mine': True,
        'sent_at': message.sent_at.isoformat(),
    }, status=201)


# ── Rebuild ──────────────────────────────────────────────────────────────────
@login_required
@require_POST
def rebuild_analysis(request):
    if not _guard(request.user, 'overview'):
        return _deny(request)
    if not (request.user.is_super_admin or request.user.is_national):
        messages.error(request, 'Only national administrators can rebuild the analysis.')
        return redirect('intelligence:overview')

    cases = list(scoped_cases(request.user).select_related(
        'category', 'district', 'region', 'station', 'offence',
    ))
    if len(cases) < 60:
        messages.error(request, 'At least 60 case records are needed before the analysis can run.')
        return redirect('intelligence:overview')

    try:
        summary = intelligence.run_pipeline(cases, explain_limit=0)
    except Exception as exc:
        messages.error(request, f'The analysis could not be completed: {exc}')
        return redirect('intelligence:overview')

    messages.success(
        request,
        'Analysis refreshed: '
        f"{summary.get('scored_cases', 0)} cases scored, "
        f"{summary.get('hotspots', 0)} hotspots, "
        f"{summary.get('patrol_plans', 0)} patrol plans, "
        f"{summary.get('links', 0)} links and "
        f"{summary.get('alerts', 0)} alerts.",
    )
    return redirect('intelligence:overview')
