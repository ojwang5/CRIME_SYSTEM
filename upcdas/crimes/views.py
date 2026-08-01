from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.views.generic import ListView, CreateView, UpdateView, DetailView
from django.urls import reverse_lazy, reverse
from django.db.models import Q, Count
from django.utils import timezone
from .models import CrimeCategory, Offence, CrimeCase, Evidence
from .forms import CrimeCategoryForm, OffenceForm, CrimeCaseForm, EvidenceForm, CaseFilterForm
from .views_offence import OffenceListView, OffenceCreateView, OffenceUpdateView, OffenceDeleteView
import json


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
        messages.success(self.request, 'Crime category created.')
        return super().form_valid(form)


class CategoryUpdateView(LoginRequiredMixin, UpdateView):
    model = CrimeCategory
    form_class = CrimeCategoryForm
    template_name = 'crimes/category_form.html'
    success_url = reverse_lazy('crimes:category_list')

    def form_valid(self, form):
        messages.success(self.request, 'Crime category updated.')
        return super().form_valid(form)


# ─── Crime Cases ──────────────────────────────────────────────────────────────
class CrimeCaseListView(LoginRequiredMixin, ListView):
    model = CrimeCase
    template_name = 'crimes/case_list.html'
    context_object_name = 'cases'
    paginate_by = 20

    def get_queryset(self):
        qs = CrimeCase.objects.select_related('category', 'district', 'region', 'station').all()
        user = self.request.user
        # Scope by role
        if user.is_regional:
            qs = qs.filter(region=user.region)
        elif user.is_district:
            qs = qs.filter(district=user.district)
        elif user.is_station_registrar:
            qs = qs.filter(station=user.station)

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
        ctx['filter_form'] = CaseFilterForm(self.request.GET)
        ctx['regions'] = Region.objects.all()
        ctx['districts'] = District.objects.select_related('region').all()
        ctx['categories'] = CrimeCategory.objects.filter(is_active=True)
        ctx['status_choices'] = CrimeCase.STATUS_CHOICES
        ctx['total_count'] = self.get_queryset().count()
        return ctx


class CrimeCaseCreateView(LoginRequiredMixin, CreateView):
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
        return response

    def get_success_url(self):
        return reverse('crimes:case_detail', kwargs={'pk': self.object.pk})


class CrimeCaseUpdateView(LoginRequiredMixin, UpdateView):
    model = CrimeCase
    form_class = CrimeCaseForm
    template_name = 'crimes/case_form.html'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, f'Case {self.object.case_number} updated.')
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('crimes:case_detail', kwargs={'pk': self.object.pk})


class CrimeCaseDetailView(LoginRequiredMixin, DetailView):
    model = CrimeCase
    template_name = 'crimes/case_detail.html'
    context_object_name = 'case'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['evidence_list'] = self.object.evidence.all()
        ctx['evidence_form'] = EvidenceForm()
        return ctx


@login_required
def add_evidence(request, case_pk):
    case = get_object_or_404(CrimeCase, pk=case_pk)
    if request.method == 'POST':
        form = EvidenceForm(request.POST, request.FILES)
        if form.is_valid():
            evidence = form.save(commit=False)
            evidence.case = case
            evidence.save()
            messages.success(request, 'Evidence uploaded successfully.')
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
        base_qs = base_qs.filter(region=user.region)
    elif user.is_district:
        base_qs = base_qs.filter(district=user.district)
    elif user.is_station_registrar:
        base_qs = base_qs.filter(station=user.station)

    cases_with_gps = base_qs.filter(
        latitude__isnull=False, longitude__isnull=False
    ).select_related('category', 'district', 'region').values(
        'case_number', 'category__name', 'district__name', 'region__name',
        'latitude', 'longitude', 'status', 'date_reported', 'victim_name'
    )[:1000]

    # Station geo — scoped
    stations_qs = PoliceStation.objects.filter(latitude__isnull=False, longitude__isnull=False)
    if user.is_district:
        stations_qs = stations_qs.filter(district=user.district)
    elif user.is_station_registrar and user.station:
        stations_qs = stations_qs.filter(pk=user.station_id)
    elif user.is_regional:
        stations_qs = stations_qs.filter(region=user.region)

    stations_geo = list(stations_qs.values('name', 'code', 'latitude', 'longitude', 'district__name'))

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

    return render(request, 'crimes/map.html', {
        'cases_json': json.dumps(list(cases_with_gps), default=str),
        'stations_json': json.dumps(stations_geo),
        'district_agg_json': json.dumps(district_agg, default=str),
        'regions': regions,
        'districts': districts,
        'categories': CrimeCategory.objects.filter(is_active=True),
    })
