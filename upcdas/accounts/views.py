from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib import messages
from django.views.generic import ListView, CreateView, UpdateView, DetailView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from .models import User
from .forms import LoginForm, UserCreateForm, UserUpdateForm
from core.models import ActivityLog
from core.services import log_activity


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


class UserListView(LoginRequiredMixin, ListView):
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


class UserCreateView(LoginRequiredMixin, CreateView):
    model = User
    form_class = UserCreateForm
    template_name = 'accounts/user_form.html'
    success_url = reverse_lazy('accounts:user_list')

    def form_valid(self, form):
        messages.success(self.request, 'User created successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created user "{form.instance.username}" ({form.instance.get_role_display()})',
            module='users', object_id=form.instance.pk,
            object_repr=form.instance.username,
        )
        return super().form_valid(form)


class UserUpdateView(LoginRequiredMixin, UpdateView):
    model = User
    form_class = UserUpdateForm
    template_name = 'accounts/user_form.html'
    success_url = reverse_lazy('accounts:user_list')

    def form_valid(self, form):
        messages.success(self.request, 'User updated successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated user "{form.instance.username}" ({form.instance.get_role_display()})',
            module='users', object_id=form.instance.pk,
            object_repr=form.instance.username,
        )
        return super().form_valid(form)


class UserDetailView(LoginRequiredMixin, DetailView):
    model = User
    template_name = 'accounts/user_detail.html'
    context_object_name = 'profile_user'
