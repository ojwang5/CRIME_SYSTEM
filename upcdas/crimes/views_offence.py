"""Offence CRUD views — super admin only."""
from django.shortcuts import redirect
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from django.urls import reverse_lazy
from .models import CrimeCategory, Offence
from .forms import OffenceForm
from core.models import ActivityLog
from core.services import log_activity


class SuperAdminMixin(UserPassesTestMixin):
    def test_func(self):
        return self.request.user.is_authenticated and self.request.user.is_super_admin

    def handle_no_permission(self):
        messages.error(self.request, "Only Super Administrators can manage categories.")
        return redirect('analytics:dashboard')


class OffenceListView(SuperAdminMixin, LoginRequiredMixin, ListView):
    model = Offence
    template_name = 'crimes/offence_list.html'
    context_object_name = 'offences'

    def get_queryset(self):
        qs = Offence.objects.select_related('category').order_by(
            'category__order', 'number', 'name',
        )
        cat_id = self.request.GET.get('category')
        if cat_id:
            qs = qs.filter(category_id=cat_id)
        q = self.request.GET.get('q', '')
        if q:
            qs = qs.filter(name__icontains=q)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['categories'] = CrimeCategory.objects.filter(is_active=True)
        ctx['total'] = Offence.objects.count()
        return ctx


class OffenceCreateView(SuperAdminMixin, LoginRequiredMixin, CreateView):
    model = Offence
    form_class = OffenceForm
    template_name = 'crimes/offence_form.html'
    success_url = reverse_lazy('crimes:offence_list')

    def form_valid(self, form):
        messages.success(self.request, f'Category "{form.instance.name}" created successfully.')
        log_activity(
            self.request, ActivityLog.ACTION_CREATE,
            f'Created category "{form.instance.name}"',
            module='offences', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


class OffenceUpdateView(SuperAdminMixin, LoginRequiredMixin, UpdateView):
    model = Offence
    form_class = OffenceForm
    template_name = 'crimes/offence_form.html'
    success_url = reverse_lazy('crimes:offence_list')

    def form_valid(self, form):
        messages.success(self.request, f'Category "{form.instance.name}" updated.')
        log_activity(
            self.request, ActivityLog.ACTION_UPDATE,
            f'Updated category "{form.instance.name}"',
            module='offences', object_id=form.instance.pk,
            object_repr=form.instance.name,
        )
        return super().form_valid(form)


class OffenceDeleteView(SuperAdminMixin, LoginRequiredMixin, DeleteView):
    model = Offence
    template_name = 'crimes/offence_confirm_delete.html'
    success_url = reverse_lazy('crimes:offence_list')

    def form_valid(self, form):
        messages.success(self.request, 'Category deleted.')
        log_activity(
            self.request, ActivityLog.ACTION_DELETE,
            f'Deleted category "{self.object.name}"',
            module='offences', object_id=self.object.pk,
            object_repr=self.object.name,
        )
        return super().form_valid(form)
