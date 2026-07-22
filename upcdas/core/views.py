from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib import messages
from django.views.generic import ListView, CreateView, UpdateView, DetailView, DeleteView
from django.urls import reverse_lazy
from .models import Region, District, PoliceStation
from .forms import RegionForm, DistrictForm, PoliceStationForm
import json


def _can_view_regions(user):
    """Only super admin and national officers may browse the full regions list."""
    return user.is_super_admin or user.is_national


# ─── Regions ──────────────────────────────────────────────────────────────────
class RegionListView(UserPassesTestMixin, LoginRequiredMixin, ListView):
    model = Region
    template_name = 'core/region_list.html'
    context_object_name = 'regions'

    def test_func(self):
        return _can_view_regions(self.request.user)

    def handle_no_permission(self):
        messages.error(self.request, "You do not have permission to view region data.")
        return redirect('analytics:dashboard')

    def get_queryset(self):
        return Region.objects.prefetch_related('districts').all()


class RegionCreateView(LoginRequiredMixin, CreateView):
    model = Region
    form_class = RegionForm
    template_name = 'core/region_form.html'
    success_url = reverse_lazy('core:region_list')

    def form_valid(self, form):
        messages.success(self.request, 'Region created successfully.')
        return super().form_valid(form)


class RegionUpdateView(LoginRequiredMixin, UpdateView):
    model = Region
    form_class = RegionForm
    template_name = 'core/region_form.html'
    success_url = reverse_lazy('core:region_list')

    def form_valid(self, form):
        messages.success(self.request, 'Region updated successfully.')
        return super().form_valid(form)


# ─── Districts ────────────────────────────────────────────────────────────────
class DistrictListView(LoginRequiredMixin, ListView):
    model = District
    template_name = 'core/district_list.html'
    context_object_name = 'districts'
    paginate_by = 30

    def get_queryset(self):
        user = self.request.user
        qs = District.objects.select_related('region')

        # Station registrars have no district browsing access — blocked at nav level
        # but enforce here too: redirect handled in dispatch
        if user.is_station_registrar:
            return District.objects.none()

        if user.is_district:
            # Scope to their own district only
            return qs.filter(pk=user.district_id) if user.district else District.objects.none()

        if user.is_regional:
            qs = qs.filter(region=user.region)
        else:
            # super_admin / national — allow region filter from GET
            region_id = self.request.GET.get('region')
            if region_id:
                qs = qs.filter(region_id=region_id)

        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        # Only higher roles see the region filter dropdown
        if user.is_super_admin or user.is_national:
            ctx['regions'] = Region.objects.all()
        else:
            ctx['regions'] = Region.objects.none()
        return ctx


class DistrictCreateView(LoginRequiredMixin, CreateView):
    model = District
    form_class = DistrictForm
    template_name = 'core/district_form.html'
    success_url = reverse_lazy('core:district_list')

    def form_valid(self, form):
        messages.success(self.request, 'District created successfully.')
        return super().form_valid(form)


class DistrictUpdateView(LoginRequiredMixin, UpdateView):
    model = District
    form_class = DistrictForm
    template_name = 'core/district_form.html'
    success_url = reverse_lazy('core:district_list')

    def form_valid(self, form):
        messages.success(self.request, 'District updated successfully.')
        return super().form_valid(form)


# ─── Police Stations ──────────────────────────────────────────────────────────
class StationListView(LoginRequiredMixin, ListView):
    model = PoliceStation
    template_name = 'core/station_list.html'
    context_object_name = 'stations'
    paginate_by = 20

    def _base_qs(self):
        user = self.request.user
        qs = PoliceStation.objects.select_related('district', 'region')
        if user.is_station_registrar:
            # Only their own station
            return qs.filter(pk=user.station_id) if user.station else PoliceStation.objects.none()
        if user.is_district:
            # All stations within their district
            return qs.filter(district=user.district) if user.district else PoliceStation.objects.none()
        if user.is_regional:
            return qs.filter(region=user.region) if user.region else PoliceStation.objects.none()
        # super_admin / national — full list, honour GET filters
        return qs

    def get_queryset(self):
        user = self.request.user
        qs = self._base_qs()
        # Only higher roles get to further filter by region/district via GET
        if user.is_super_admin or user.is_national:
            region_id = self.request.GET.get('region')
            district_id = self.request.GET.get('district')
            if region_id:
                qs = qs.filter(region_id=region_id)
            if district_id:
                qs = qs.filter(district_id=district_id)
        q = self.request.GET.get('q', '')
        if q:
            qs = qs.filter(name__icontains=q) | qs.filter(code__icontains=q)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        # Filter dropdowns only for higher roles
        if user.is_super_admin or user.is_national:
            ctx['regions'] = Region.objects.all()
            ctx['districts'] = District.objects.select_related('region').all()
        elif user.is_regional:
            ctx['regions'] = Region.objects.none()
            ctx['districts'] = District.objects.filter(region=user.region).select_related('region')
        else:
            ctx['regions'] = Region.objects.none()
            ctx['districts'] = District.objects.none()
        # Geo data scoped to same base queryset
        geo_qs = self._base_qs().filter(latitude__isnull=False, longitude__isnull=False)
        ctx['stations_geo'] = json.dumps(
            list(geo_qs.values('name', 'code', 'latitude', 'longitude', 'district__name'))
        )
        return ctx


class StationCreateView(LoginRequiredMixin, CreateView):
    model = PoliceStation
    form_class = PoliceStationForm
    template_name = 'core/station_form.html'
    success_url = reverse_lazy('core:station_list')

    def form_valid(self, form):
        messages.success(self.request, 'Police station created successfully.')
        return super().form_valid(form)


class StationUpdateView(LoginRequiredMixin, UpdateView):
    model = PoliceStation
    form_class = PoliceStationForm
    template_name = 'core/station_form.html'
    success_url = reverse_lazy('core:station_list')

    def form_valid(self, form):
        messages.success(self.request, 'Police station updated successfully.')
        return super().form_valid(form)


class StationDetailView(LoginRequiredMixin, DetailView):
    model = PoliceStation
    template_name = 'core/station_detail.html'
    context_object_name = 'station'
