from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.views.generic import ListView, CreateView, UpdateView, DetailView, DeleteView
from django.urls import reverse_lazy
from .models import Region, District, PoliceStation
from .forms import RegionForm, DistrictForm, PoliceStationForm
import json


# ─── Regions ──────────────────────────────────────────────────────────────────
class RegionListView(LoginRequiredMixin, ListView):
    model = Region
    template_name = 'core/region_list.html'
    context_object_name = 'regions'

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
        qs = District.objects.select_related('region').all()
        region_id = self.request.GET.get('region')
        if region_id:
            qs = qs.filter(region_id=region_id)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['regions'] = Region.objects.all()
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

    def get_queryset(self):
        qs = PoliceStation.objects.select_related('district', 'region').all()
        region_id = self.request.GET.get('region')
        district_id = self.request.GET.get('district')
        q = self.request.GET.get('q', '')
        if region_id:
            qs = qs.filter(region_id=region_id)
        if district_id:
            qs = qs.filter(district_id=district_id)
        if q:
            qs = qs.filter(name__icontains=q) | qs.filter(code__icontains=q)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['regions'] = Region.objects.all()
        ctx['districts'] = District.objects.select_related('region').all()
        # Stations for map
        stations_geo = list(PoliceStation.objects.filter(
            latitude__isnull=False, longitude__isnull=False
        ).values('name', 'code', 'latitude', 'longitude', 'district__name'))
        ctx['stations_geo'] = json.dumps(stations_geo)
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
