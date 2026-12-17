from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib import messages
from django.views.generic import ListView, CreateView, UpdateView, DetailView
from django.urls import reverse_lazy, reverse
from django.db.models import Q, Count
from django.utils import timezone
from .models import CrimeCategory, Offence, CrimeCase, Evidence
from .forms import CrimeCategoryForm, OffenceForm, CrimeCaseForm, EvidenceForm, CaseFilterForm
from .views_offence import OffenceListView, OffenceCreateView, OffenceUpdateView, OffenceDeleteView
from core.access import (
    can_create_cases, can_edit_cases, scope_cases, scope_districts,
    scope_regions, scope_stations,
)
from core.models import ActivityLog
from core.services import log_activity
import json


class CaseCreatePermissionMixin(UserPassesTestMixin):
    def test_func(self):
        return can_create_cases(self.request.user)

    def handle_no_permission(self):
        messages.error(self.request, 'You do not have permission to open a new case.')
        return redirect('crimes:case_list')


class CaseEditPermissionMixin(UserPassesTestMixin):
    def test_func(self):
        return can_edit_cases(self.request.user)

    def handle_no_permission(self):
        messages.error(self.request, 'You do not have permission to change this case.')
        return redirect('crimes:case_list')


# ─── Crime Categories ─────────────────────────────────────────────────────────
class CategoryListView(LoginRequiredMixin, ListView):
    model = CrimeCategory
    template_name = 'crimes/category_list.html'
    context_object_name = 'categories'


class CategoryCreateView(LoginRequiredMixin, CreateView):
    model = CrimeCategory
    form_class = CrimeCategoryForm
    template_name = 'crimes/category_form.html'
    success_url = reverse_lazy('crimes:category_list')

    def form_valid(self, form):
        messages.success(self.request, 'Crime offence created.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created crime offence "{form.instance.name}"',
            module='categories', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


class CategoryUpdateView(LoginRequiredMixin, UpdateView):
    model = CrimeCategory
    form_class = CrimeCategoryForm
    template_name = 'crimes/category_form.html'
    success_url = reverse_lazy('crimes:category_list')

    def form_valid(self, form):
        messages.success(self.request, 'Crime offence updated.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated crime offence "{form.instance.name}"',
            module='categories', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


# ─── Crime Cases ──────────────────────────────────────────────────────────────
class CrimeCaseListView(LoginRequiredMixin, ListView):
    model = CrimeCase
    template_name = 'crimes/case_list.html'
    context_object_name = 'cases'
    paginate_by = 20

    def get_queryset(self):
        qs = CrimeCase.objects.select_related('category', 'offence', 'district', 'region', 'station').all()
        user = self.request.user
        qs = scope_cases(qs, user)

        # Filters
        q = self.request.GET.get('q', '')
        if q:
            qs = qs.filter(
                Q(case_number__icontains=q) | Q(victim_name__icontains=q) |
                Q(suspect_name__icontains=q) | Q(narrative__icontains=q)
            )
        region_id = self.request.GET.get('region')
        district_id = self.request.GET.get('district')
        category_id = self.request.GET.get('category')
        status = self.request.GET.get('status')
        year = self.request.GET.get('year')
        month = self.request.GET.get('month')
        if region_id:
            qs = qs.filter(region_id=region_id)
        if district_id:
            qs = qs.filter(district_id=district_id)
        if category_id:
            qs = qs.filter(category_id=category_id)
        if status:
            qs = qs.filter(status=status)
        if year:
            qs = qs.filter(year=year)
        if month:
            qs = qs.filter(month=month)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from core.models import Region, District
        user = self.request.user
        ctx['filter_form'] = CaseFilterForm(self.request.GET, user=user)
        ctx['regions'] = scope_regions(Region.objects.all(), user)
        ctx['districts'] = scope_districts(
            District.objects.select_related('region'), user,
        )
        ctx['categories'] = CrimeCategory.objects.filter(is_active=True)
        ctx['status_choices'] = CrimeCase.STATUS_CHOICES
        ctx['total_count'] = self.get_queryset().count()
        ctx['can_edit_cases'] = can_edit_cases(user)
        ctx['can_create_cases'] = can_create_cases(user)
        return ctx


class CrimeCaseCreateView(CaseCreatePermissionMixin, LoginRequiredMixin, CreateView):
    model = CrimeCase
    form_class = CrimeCaseForm
    template_name = 'crimes/case_form.html'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, f'Crime case {self.object.case_number} created successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created crime case {self.object.case_number}',
            module='cases', object_id=self.object.pk,
            object_repr=self.object.case_number,
        )
        return response

    def get_success_url(self):
        return reverse('crimes:case_detail', kwargs={'pk': self.object.pk})


class CrimeCaseUpdateView(CaseEditPermissionMixin, LoginRequiredMixin, UpdateView):
    model = CrimeCase
    form_class = CrimeCaseForm
    template_name = 'crimes/case_form.html'

    def get_queryset(self):
        qs = CrimeCase.objects.select_related('category', 'offence', 'district', 'region', 'station')
        return scope_cases(qs, self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, f'Case {self.object.case_number} updated.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated crime case {self.object.case_number}',
            module='cases', object_id=self.object.pk,
            object_repr=self.object.case_number,
        )
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('crimes:case_detail', kwargs={'pk': self.object.pk})


class CrimeCaseDetailView(LoginRequiredMixin, DetailView):
    model = CrimeCase
    template_name = 'crimes/case_detail.html'
    context_object_name = 'case'

    def get_queryset(self):
        qs = CrimeCase.objects.select_related('category', 'offence', 'district', 'region', 'station')
        return scope_cases(qs, self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['evidence_list'] = self.object.evidence.all()
        ctx['evidence_form'] = EvidenceForm()
        ctx['can_edit_case'] = can_edit_cases(self.request.user)
        return ctx


@login_required
def add_evidence(request, case_pk):
    case = get_object_or_404(
        scope_cases(CrimeCase.objects.all(), request.user), pk=case_pk,
    )
    if not can_edit_cases(request.user):
        messages.error(request, 'You do not have permission to upload evidence for this case.')
        return redirect('crimes:case_detail', pk=case_pk)
    if request.method == 'POST':
        form = EvidenceForm(request.POST, request.FILES)
        if form.is_valid():
            evidence = form.save(commit=False)
            evidence.case = case
            evidence.save()
            messages.success(request, 'Evidence uploaded successfully.')
            log_activity(
                request, ActivityLog.ACTION_UPLOAD,
                f'Uploaded evidence "{evidence.title}" for case {case.case_number}',
                module='evidence', object_id=evidence.pk,
                object_repr=evidence.title,
            )
        else:
            messages.error(request, 'Error uploading evidence. Please check the form.')
    return redirect('crimes:case_detail', pk=case_pk)


@login_required
def crime_map(request):
    """Interactive crime map with GPS coordinates and heatmap."""
    from core.models import Region, District, PoliceStation

    user = request.user
    # Scope base queryset by role
    base_qs = CrimeCase.objects.all()
    if user.is_regional:
        base_qs = base_qs.filter(region_id=user.region_id) if user.region_id else base_qs.none()
    elif user.is_district:
        base_qs = base_qs.filter(district_id=user.district_id) if user.district_id else base_qs.none()
    elif user.is_station_registrar:
        base_qs = base_qs.filter(station_id=user.station_id) if user.station_id else base_qs.none()

    cases_with_gps = base_qs.filter(
        latitude__isnull=False, longitude__isnull=False
    ).select_related('category', 'district', 'region').values(
        'id', 'case_number', 'category__name', 'district__name', 'region__name',
        'latitude', 'longitude', 'status', 'date_reported', 'date_occurred',
        'time_occurred', 'time_of_day',
        'victim_name', 'suspect_name', 'village', 'sub_county',
    )[:1000]

    # Attach the stored offence assessment so the popup can show it.
    from ai_engine.models import CasePrediction, Hotspot, PatrolPlan
    from ai_engine.ml.features import DAY_NAMES
    case_rows = list(cases_with_gps)
    predictions = {
        row.case_id: row
        for row in CasePrediction.objects.filter(
            case_id__in=[row['id'] for row in case_rows]
        ).select_related('predicted_category').order_by('created_at')
    }
    status_labels = dict(CrimeCase.STATUS_CHOICES)
    for row in case_rows:
        prediction = predictions.get(row['id'])
        row['predicted_category'] = (
            prediction.predicted_category.name
            if prediction and prediction.predicted_category_id else ''
        )
        row['prediction_confidence'] = (
            round(prediction.confidence * 100) if prediction else None
        )
        row['status_label'] = status_labels.get(row['status'], row['status'])

    # Intelligence layers — scoped to the same area as the case data.
    hotspot_qs = Hotspot.objects.select_related('region', 'district', 'predicted_category')
    plan_qs = PatrolPlan.objects.select_related('district', 'district__region', 'expected_category')
    if user.is_regional:
        hotspot_qs = hotspot_qs.filter(region_id=user.region_id) if user.region_id else hotspot_qs.none()
        plan_qs = plan_qs.filter(district__region_id=user.region_id) if user.region_id else plan_qs.none()
    elif user.is_district:
        hotspot_qs = hotspot_qs.filter(district_id=user.district_id) if user.district_id else hotspot_qs.none()
        plan_qs = plan_qs.filter(district_id=user.district_id) if user.district_id else plan_qs.none()
    elif user.is_station_registrar:
        if user.station_id:
            hotspot_qs = hotspot_qs.filter(district_id=user.station.district_id)
            plan_qs = plan_qs.filter(district_id=user.station.district_id)
        else:
            hotspot_qs = hotspot_qs.none()
            plan_qs = plan_qs.none()

    hotspots_geo = [
        {
            'lat': hotspot.center_lat,
            'lon': hotspot.center_lon,
            'radius': hotspot.radius_km,
            'risk': hotspot.risk_score,
            'level': hotspot.risk_level,
            'category': hotspot.predicted_category.name if hotspot.predicted_category_id else '',
            'district': hotspot.district.name if hotspot.district_id else '',
            'region': hotspot.region.name,
            'predicted': round(hotspot.predicted_count, 1),
            'confidence': round(hotspot.confidence),
            'window': hotspot.patrol_window,
            'trend': hotspot.trend,
        }
        for hotspot in hotspot_qs.order_by('-risk_score')[:60]
        if hotspot.center_lat is not None and hotspot.center_lon is not None
    ]

    plans_geo = [
        {
            'lat': plan.latitude,
            'lon': plan.longitude,
            'district': plan.district.name,
            'region': plan.district.region.name if plan.district_id and plan.district.region_id else '',
            'day': DAY_NAMES[plan.day_of_week] if 0 <= plan.day_of_week < 7 else '',
            'window': f'{plan.hour_start:02d}:00–{plan.hour_end:02d}:59',
            'priority': plan.priority,
            'category': plan.expected_category.name if plan.expected_category_id else '',
            'confidence': round(plan.confidence),
        }
        for plan in plan_qs.filter(priority__in=['high', 'medium'])[:80]
        if plan.latitude is not None and plan.longitude is not None
    ]

    # Station geo — scoped
    stations_qs = PoliceStation.objects.filter(latitude__isnull=False, longitude__isnull=False)
    if user.is_district:
        stations_qs = stations_qs.filter(district_id=user.district_id) if user.district_id else stations_qs.none()
    elif user.is_station_registrar:
        stations_qs = stations_qs.filter(pk=user.station_id) if user.station_id else stations_qs.none()
    elif user.is_regional:
        stations_qs = stations_qs.filter(region_id=user.region_id) if user.region_id else stations_qs.none()

    def _station_rank(s):
        name = (s.get('name') or '').lower()
        code = (s.get('code') or '').lower()
        score = 9
        if 'central' in name or 'cps' in name or 'hq' in name or 'headquarter' in name:
            score = 0
        elif 'main' in name or 'division' in name:
            score = 1
        elif 'district' in name:
            score = 2
        return (score, name, code)

    station_rows = list(
        stations_qs.values('name', 'code', 'latitude', 'longitude', 'district__name', 'district_id')
    )

    # Show all division/stations when the user is scoped to a specific area
    # (or has filtered to one) so they can access a given division/district.
    # For national wide view, keep one representative station per district to
    # avoid map congestion.
    show_all_stations = bool(
        user.is_station_registrar or user.is_district or user.is_regional
        or request.GET.get('district') or request.GET.get('region')
    )
    if show_all_stations:
        stations_geo = [
            {k: v for k, v in s.items() if k != 'district_id'}
            for s in sorted(station_rows, key=lambda x: ((x.get('district__name') or ''), (x.get('name') or '')))
        ]
    else:
        stations_by_district = {}
        for s in station_rows:
            key = s.get('district_id') or s.get('district__name') or s.get('name')
            current = stations_by_district.get(key)
            if current is None or _station_rank(s) < _station_rank(current):
                stations_by_district[key] = s
        stations_geo = [
            {k: v for k, v in s.items() if k != 'district_id'}
            for s in sorted(stations_by_district.values(), key=lambda x: ((x.get('district__name') or ''), (x.get('name') or '')))
        ]

    # District aggregates for district-level heatmap scope
    district_agg = list(
        base_qs.filter(latitude__isnull=False, longitude__isnull=False)
        .values('district__name', 'district__id')
        .annotate(count=Count('id'))
        .order_by('district__name')
    )

    # Regions & districts for filter dropdowns
    if user.is_super_admin or user.is_national:
        regions = Region.objects.all()
        districts = District.objects.select_related('region').all()
    elif user.is_regional:
        regions = Region.objects.filter(pk=user.region_id)
        districts = District.objects.filter(region=user.region).select_related('region')
    elif user.is_district:
        regions = Region.objects.none()
        districts = District.objects.filter(pk=user.district_id)
    else:
        regions = Region.objects.none()
        districts = District.objects.none()

    # Initial filters — used by assistant deep links such as
    # /crimes/map/?district=Kampala&category=Robbery&status=open
    def _resolve(model_qs, raw_value):
        value = (raw_value or '').strip()
        if not value:
            return None
        if value.isdigit():
            return model_qs.filter(pk=int(value)).first()
        return model_qs.filter(name__iexact=value).first()

    region_obj = _resolve(regions, request.GET.get('region'))
    district_obj = _resolve(districts, request.GET.get('district'))
    category_obj = _resolve(
        CrimeCategory.objects.filter(is_active=True), request.GET.get('category')
    )
    valid_statuses = {key for key, _ in CrimeCase.STATUS_CHOICES}
    status_value = (request.GET.get('status') or '').strip()
    if status_value not in valid_statuses:
        status_value = ''

    initial_filters = {
        'region': region_obj.name if region_obj else '',
        'district': district_obj.name if district_obj else '',
        'category': category_obj.name if category_obj else '',
        'status': status_value,
        'q': (request.GET.get('q') or '').strip(),
        'start': (request.GET.get('start') or '').strip(),
        'end': (request.GET.get('end') or '').strip(),
    }

    # Default the map to the officer's assigned area of responsibility so they
    # land on "their" map immediately (explicit URL filters still win).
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

    if not initial_filters['region'] and not request.GET.get('region') and assigned_region:
        initial_filters['region'] = assigned_region
    if not initial_filters['district'] and not request.GET.get('district') and assigned_district:
        initial_filters['district'] = assigned_district

    user_scope = {
        'role': getattr(user, 'role', ''),
        'role_label': user.get_role_display() if hasattr(user, 'get_role_display') else '',
        'region': assigned_region,
        'district': assigned_district,
        'station': user.station.name if getattr(user, 'is_station_registrar', False) and user.station_id else '',
        'station_lat': user.station.latitude if getattr(user, 'is_station_registrar', False) and user.station_id else None,
        'station_lon': user.station.longitude if getattr(user, 'is_station_registrar', False) and user.station_id else None,
        'is_national': bool(user.is_super_admin or user.is_national or getattr(user, 'is_intelligence', False)),
    }

    return render(request, 'crimes/map.html', {
        'cases_json': json.dumps(case_rows, default=str),
        'stations_json': json.dumps(stations_geo),
        'district_agg_json': json.dumps(district_agg, default=str),
        'hotspots_json': json.dumps(hotspots_geo, default=str),
        'plans_json': json.dumps(plans_geo, default=str),
        'initial_filters_json': json.dumps(initial_filters),
        'user_scope_json': json.dumps(user_scope, default=str),
        'status_choices': CrimeCase.STATUS_CHOICES,
        'case_url_base': reverse('crimes:case_detail', args=[0]).replace('/0/', '/'),
        'tile_url_template': reverse(
            'core:map_tile', args=['STYLE', 0, 0, 0]
        ).replace('/STYLE/0/0/0.png', '/{style}/{z}/{x}/{y}.png'),
        'regions': regions,
        'districts': districts,
        'categories': CrimeCategory.objects.filter(is_active=True),
        'user_scope': user_scope,
    })
