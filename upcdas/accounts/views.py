from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib import messages
from django.http import JsonResponse
from django.views.generic import ListView, CreateView, UpdateView, DetailView
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.urls import reverse_lazy
from .models import INTELLIGENCE_SECTIONS, User
from .forms import LoginForm, UserCreateForm, UserUpdateForm
from core.models import ActivityLog, District, PoliceStation
from core.services import log_activity


class UserViewerMixin(UserPassesTestMixin):
    """Allow user browsing for national administrators, editing only superadmins."""

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and user.can_manage_users

    def handle_no_permission(self):
        messages.error(self.request, 'You do not have permission to manage users.')
        return redirect('analytics:dashboard')


class SuperAdminUserMixin(UserPassesTestMixin):
    """Only the Super Administrator may create or change user accounts."""

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and user.is_super_admin

    def handle_no_permission(self):
        messages.error(self.request, 'Only Super Administrators can create or change users.')
        return redirect('accounts:user_list')


def login_view(request):
    if request.user.is_authenticated:
        return redirect('analytics:dashboard')
    form = LoginForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.get_user()
        login(request, user)
        messages.success(request, f'Welcome back, {user.get_full_name() or user.username}!')
        log_activity(
            request, ActivityLog.ACTION_LOGIN,
            f'User logged in successfully',
            module='auth', object_id=user.pk,
            object_repr=user.username,
        )
        next_url = request.GET.get('next', '')
        return redirect(next_url if next_url else 'analytics:dashboard')
    return render(request, 'registration/login.html', {'form': form})


def logout_view(request):
    user = request.user
    log_activity(
        request, ActivityLog.ACTION_LOGOUT,
        'User logged out',
        module='auth',
        object_id=user.pk if user.is_authenticated else None,
        object_repr=user.username if user.is_authenticated else None,
    )
    logout(request)
    messages.info(request, 'You have been signed out successfully.')
    return redirect('accounts:login')


@login_required
def profile_view(request):
    """View and edit own profile (non-admin fields)."""
    return render(request, 'accounts/profile.html', {'profile_user': request.user})


@login_required
def password_change_view(request):
    """Allow any logged-in officer to change their own password."""
    form = PasswordChangeForm(user=request.user, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)   # keep session alive
        messages.success(request, 'Password changed successfully. Please log in again if you were on another device.')
        return redirect('accounts:profile')
    return render(request, 'accounts/password_change.html', {'form': form})


class UserListView(UserViewerMixin, LoginRequiredMixin, ListView):
    model = User
    template_name = 'accounts/user_list.html'
    context_object_name = 'users'
    paginate_by = 20

    def get_queryset(self):
        qs = User.objects.select_related('region', 'district', 'station').order_by('last_name')
        q = self.request.GET.get('q', '')
        if q:
            qs = qs.filter(first_name__icontains=q) | qs.filter(
                last_name__icontains=q) | qs.filter(username__icontains=q)
        role = self.request.GET.get('role', '')
        if role:
            qs = qs.filter(role=role)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['role_choices'] = User.ROLE_CHOICES
        return ctx


class UserCreateView(SuperAdminUserMixin, LoginRequiredMixin, CreateView):
    model = User
    form_class = UserCreateForm
    template_name = 'accounts/user_form.html'
    success_url = reverse_lazy('accounts:user_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request_user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, 'User created successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created user "{form.instance.username}" ({form.instance.get_role_display()})',
            module='users', object_id=form.instance.pk,
            object_repr=form.instance.username,
        )
        return super().form_valid(form)


class UserUpdateView(SuperAdminUserMixin, LoginRequiredMixin, UpdateView):
    model = User
    form_class = UserUpdateForm
    template_name = 'accounts/user_form.html'
    success_url = reverse_lazy('accounts:user_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request_user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, 'User updated successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated user "{form.instance.username}" ({form.instance.get_role_display()})',
            module='users', object_id=form.instance.pk,
            object_repr=form.instance.username,
        )
        return super().form_valid(form)


class UserDetailView(UserViewerMixin, LoginRequiredMixin, DetailView):
    model = User
    template_name = 'accounts/user_detail.html'
    context_object_name = 'profile_user'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        profile_user = ctx['profile_user']
        ctx['intelligence_sections'] = [
            label for key, label in INTELLIGENCE_SECTIONS
            if key in profile_user.intelligence_section_keys
        ]
        return ctx


@login_required
def districts_by_region(request):
    # Return districts for a region (used by user create/edit form).
    from django.db.models import Q

    region_id = request.GET.get('region_id')
    qs = District.objects.select_related('region').order_by('name')
    if region_id:
        # Include districts that belong to the region OR host stations/divisions assigned to it
        # (supports policing regions like KMP whose divisions cross district lines).
        qs = qs.filter(Q(region_id=region_id) | Q(stations__region_id=region_id)).distinct()
    data = [{'id': d.id, 'name': d.name, 'region_id': d.region_id} for d in qs]
    return JsonResponse({'results': data})


@login_required
def stations_by_area(request):
    # Return police stations/divisions for a region/district (used by user create/edit form).
    from django.db.models import Q

    region_id = request.GET.get('region_id')
    district_id = request.GET.get('district_id')
    qs = PoliceStation.objects.select_related('district', 'region').order_by('name')
    if district_id and region_id:
        # Strict to the selected policing region so divisions from other regions
        # in the same district (e.g. KMP North vs KMP South) do not leak.
        qs = qs.filter(district_id=district_id, region_id=region_id)
    elif district_id:
        qs = qs.filter(district_id=district_id)
    elif region_id:
        qs = qs.filter(region_id=region_id)
    data = [{'id': s.id, 'name': s.name, 'district_id': s.district_id, 'region_id': s.region_id} for s in qs]
    return JsonResponse({'results': data})
