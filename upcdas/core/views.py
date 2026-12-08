import json
import urllib.error
import urllib.request

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.cache import cache
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse_lazy
from django.views.generic import ListView, CreateView, UpdateView, DetailView, DeleteView

from .access import scope_districts, scope_regions, scope_stations
from .forms import RegionForm, DistrictForm, PoliceStationForm
from .models import Region, District, PoliceStation, ActivityLog
from .services import log_activity


# Basemap providers are whitelisted. Requests are made server-side so we can
# send the User-Agent that the OpenStreetMap/Carto usage policies require —
# a browser cannot set that header for tile <img> requests.
MAP_TILE_SOURCES = {
    'positron': 'https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png',
    'voyager': 'https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png',
    'dark': 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png',
    'satellite': (
        'https://server.arcgisonline.com/ArcGIS/rest/services/'
        'World_Imagery/MapServer/tile/{z}/{y}/{x}'
    ),
}


OFFLINE_TILE_CACHE_KEY = 'map_tile_upstream_offline'


def _offline_tile_bytes():
    path = settings.BASE_DIR / 'static' / 'img' / 'offline_tile.png'
    try:
        return path.read_bytes()
    except OSError:
        return None


def _offline_tile_response():
    """Serve the neutral local tile, flagging the fallback to the map JS."""
    fallback = _offline_tile_bytes()
    if fallback:
        response = HttpResponse(fallback, content_type='image/png')
        # Keep the retry window short: a fallback must not stay in the browser
        # cache for long once the connection comes back.
        response['Cache-Control'] = 'public, max-age=300'
        response['X-Map-Offline'] = '1'
        return response
    return HttpResponse(status=204)


@login_required
def map_tile(request, style, z, x, y):
    """Proxy a basemap tile with a policy-compliant User-Agent.

    When the provider cannot be reached the map receives a neutral local tile
    instead of a broken image, so incident markers remain usable offline.
    Upstream tiles are left to the browser's HTTP cache (a week). A short
    negative cache stops every tile request from waiting for the same network
    timeout while the machine is offline; the first successful request clears
    it again.
    """
    source = MAP_TILE_SOURCES.get(style)
    max_index = 2 ** z if 0 <= z <= 18 else 0
    if not source or not (0 <= x < max_index and 0 <= y < max_index):
        return HttpResponse(status=404)

    if cache.get(OFFLINE_TILE_CACHE_KEY) and request.GET.get('retry') != '1':
        return _offline_tile_response()

    # Spread requests across Carto's subdomains so a single host does not
    # become a bottleneck while the browser is loading many tiles.
    subdomain = 'abc'[(x + y) % 3]
    url = source.format(z=z, x=x, y=y, s=subdomain)
    request_headers = {
        'User-Agent': settings.MAP_TILE_USER_AGENT,
        'Accept': 'image/png,image/*;q=0.8,*/*;q=0.5',
        'Referer': request.build_absolute_uri('/crimes/map/'),
    }
    try:
        req = urllib.request.Request(url, headers=request_headers)
        with urllib.request.urlopen(req, timeout=settings.MAP_TILE_TIMEOUT) as upstream:
            data = upstream.read(2 * 1024 * 1024)
            if upstream.status == 200 and data:
                cache.delete(OFFLINE_TILE_CACHE_KEY)
                response = HttpResponse(
                    data,
                    content_type=upstream.headers.get('Content-Type', 'image/png'),
                )
                response['Cache-Control'] = 'public, max-age=604800'
                return response
    except (urllib.error.URLError, OSError, ValueError):
        pass

    cache.set(
        OFFLINE_TILE_CACHE_KEY, True, settings.MAP_TILE_RETRY_SECONDS
    )
    return _offline_tile_response()


def _can_view_regions(user):
    """Super admin, national and regional officers may browse region data (scoped)."""
    return (
        user.is_super_admin
        or user.is_national
        or user.is_regional
    )


class LocationManageMixin(UserPassesTestMixin):
    """Only national administrators may change the region/district/station tree."""

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and (user.is_super_admin or user.is_national)

    def handle_no_permission(self):
        messages.error(self.request, "You do not have permission to change location records.")
        return redirect('analytics:dashboard')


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
        qs = Region.objects.prefetch_related('districts')
        return scope_regions(qs, self.request.user)


class RegionCreateView(LocationManageMixin, LoginRequiredMixin, CreateView):
    model = Region
    form_class = RegionForm
    template_name = 'core/region_form.html'
    success_url = reverse_lazy('core:region_list')

    def form_valid(self, form):
        messages.success(self.request, 'Region created successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created region "{form.instance.name}"',
            module='regions', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


class RegionUpdateView(LocationManageMixin, LoginRequiredMixin, UpdateView):
    model = Region
    form_class = RegionForm
    template_name = 'core/region_form.html'
    success_url = reverse_lazy('core:region_list')

    def form_valid(self, form):
        messages.success(self.request, 'Region updated successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated region "{form.instance.name}"',
            module='regions', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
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
        # but enforce here too.
        if user.is_station_registrar:
            return District.objects.none()

        qs = scope_districts(qs, user)
        if user.is_super_admin or user.is_national:
            # Higher roles may narrow the list with the region filter.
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


class DistrictCreateView(LocationManageMixin, LoginRequiredMixin, CreateView):
    model = District
    form_class = DistrictForm
    template_name = 'core/district_form.html'
    success_url = reverse_lazy('core:district_list')

    def form_valid(self, form):
        messages.success(self.request, 'District created successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created district "{form.instance.name}"',
            module='districts', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


class DistrictUpdateView(LocationManageMixin, LoginRequiredMixin, UpdateView):
    model = District
    form_class = DistrictForm
    template_name = 'core/district_form.html'
    success_url = reverse_lazy('core:district_list')

    def form_valid(self, form):
        messages.success(self.request, 'District updated successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated district "{form.instance.name}"',
            module='districts', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


# ─── Police Stations ──────────────────────────────────────────────────────────
class StationListView(LoginRequiredMixin, ListView):
    model = PoliceStation
    template_name = 'core/station_list.html'
    context_object_name = 'stations'
    paginate_by = 20

    def _base_qs(self):
        qs = PoliceStation.objects.select_related('district', 'region')
        return scope_stations(qs, self.request.user)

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


class StationCreateView(LocationManageMixin, LoginRequiredMixin, CreateView):
    model = PoliceStation
    form_class = PoliceStationForm
    template_name = 'core/station_form.html'
    success_url = reverse_lazy('core:station_list')

    def form_valid(self, form):
        messages.success(self.request, 'Police station created successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created police station "{form.instance.name}" ({form.instance.code})',
            module='stations', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


class StationUpdateView(LocationManageMixin, LoginRequiredMixin, UpdateView):
    model = PoliceStation
    form_class = PoliceStationForm
    template_name = 'core/station_form.html'
    success_url = reverse_lazy('core:station_list')

    def form_valid(self, form):
        messages.success(self.request, 'Police station updated successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated police station "{form.instance.name}" ({form.instance.code})',
            module='stations', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


class StationDetailView(LoginRequiredMixin, DetailView):
    model = PoliceStation
    template_name = 'core/station_detail.html'
    context_object_name = 'station'

    def get_queryset(self):
        qs = PoliceStation.objects.select_related('district', 'region')
        return scope_stations(qs, self.request.user)


# ─── Activity Log (super admin only) ─────────────────────────────────────────
class ActivityLogListView(UserPassesTestMixin, LoginRequiredMixin, ListView):
    model = ActivityLog
    template_name = 'core/activity_log.html'
    context_object_name = 'logs'
    paginate_by = 25

    def test_func(self):
        return self.request.user.is_authenticated and self.request.user.is_super_admin

    def handle_no_permission(self):
        messages.error(self.request, "You do not have permission to view the activity log.")
        return redirect('analytics:dashboard')

    def get_queryset(self):
        qs = ActivityLog.objects.select_related('user').all()
        action = self.request.GET.get('action')
        module = self.request.GET.get('module')
        q = self.request.GET.get('q', '')
        if action:
            qs = qs.filter(action=action)
        if module:
            qs = qs.filter(module=module)
        if q:
            qs = qs.filter(
                Q(description__icontains=q)
                | Q(user__username__icontains=q)
                | Q(user__first_name__icontains=q)
                | Q(user__last_name__icontains=q)
                | Q(object_repr__icontains=q)
            )
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['action_choices'] = ActivityLog.ACTION_CHOICES
        ctx['modules'] = (
            ActivityLog.objects.exclude(module='')
            .values_list('module', flat=True).distinct().order_by('module')
        )
        return ctx
