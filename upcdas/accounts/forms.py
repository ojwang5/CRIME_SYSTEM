from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm, UserChangeForm
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Submit, Row, Column, Field, Fieldset, HTML
from .models import INTELLIGENCE_SECTIONS, INTELLIGENCE_SECTION_KEYS, User


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = 'form-signin'
        self.helper.layout = Layout(
            Field('username', css_class='form-control', placeholder='Username'),
            Field('password', css_class='form-control', placeholder='Password'),
            Submit('login', 'Sign In', css_class='btn btn-primary btn-lg w-100 mt-3'),
        )
        self.fields['username'].widget.attrs.update({'autofocus': True})


class IntelligencePermissionMixin:
    """Expose intelligence module checkboxes to Super Administrators only."""

    def _setup_intelligence_permissions(self, request_user):
        self._can_edit_intelligence = bool(
            request_user is not None
            and getattr(request_user, 'is_super_admin', False)
        )
        if not self._can_edit_intelligence:
            self.fields.pop('intelligence_permissions', None)
            return
        # Add dynamically: this mixin is not a Form subclass, so a class-level
        # declared Field would not be picked up by Django's form metaclass.
        self.fields['intelligence_permissions'] = forms.MultipleChoiceField(
            choices=INTELLIGENCE_SECTIONS,
            required=False,
            widget=forms.CheckboxSelectMultiple,
            label='Intelligence module access',
        )
        if self.instance and self.instance.pk:
            initial = sorted(self.instance.intelligence_section_keys)
        else:
            initial = list(INTELLIGENCE_SECTION_KEYS)
        self.fields['intelligence_permissions'].initial = initial

    def _scope_location_fields(self):
        # Limit district/station choices to the selected area of responsibility.
        # Includes districts/stations that belong to the region OR are assigned to
        # the region (supports KMP policing divisions that cross district lines).
        from django.db.models import Q
        from core.models import District, PoliceStation

        region_id = None
        district_id = None
        if self.is_bound:
            region_id = self.data.get('region') or None
            district_id = self.data.get('district') or None
        else:
            if getattr(self.instance, 'region_id', None):
                region_id = self.instance.region_id
            if getattr(self.instance, 'district_id', None):
                district_id = self.instance.district_id
            region_id = region_id or self.initial.get('region')
            district_id = district_id or self.initial.get('district')

        if not region_id:
            region_id = None
        if not district_id:
            district_id = None

        # If a district is chosen, infer region when missing.
        if district_id and not region_id:
            try:
                region_id = District.objects.only('id', 'region_id').get(pk=district_id).region_id
            except District.DoesNotExist:
                district_id = None

        if 'district' in self.fields:
            qs = District.objects.select_related('region').order_by('name')
            if region_id:
                qs = qs.filter(Q(region_id=region_id) | Q(stations__region_id=region_id)).distinct()
            self.fields['district'].queryset = qs

        if 'station' in self.fields:
            qs = PoliceStation.objects.select_related('district', 'region').order_by('name')
            if district_id and region_id:
                # Strict to the selected policing region so divisions from other regions
                # in the same district (e.g. KMP North vs KMP South) do not leak.
                qs = qs.filter(district_id=district_id, region_id=region_id)
            elif district_id:
                qs = qs.filter(district_id=district_id)
            elif region_id:
                qs = qs.filter(region_id=region_id)
            self.fields['station'].queryset = qs

        # Server-side safety: if bound district is not valid for the selected region, clear it.
        if self.is_bound and region_id and district_id:
            valid_district = District.objects.filter(pk=district_id).filter(
                Q(region_id=region_id) | Q(stations__region_id=region_id)
            ).exists()
            if not valid_district:
                data = self.data.copy()
                data['district'] = ''
                data['station'] = ''
                self.data = data
                self.fields['district'].queryset = District.objects.filter(
                    Q(region_id=region_id) | Q(stations__region_id=region_id)
                ).distinct().order_by('name')
                self.fields['station'].queryset = PoliceStation.objects.filter(
                    Q(region_id=region_id) | Q(district__region_id=region_id)
                ).order_by('name')

    def _intelligence_fieldset(self):
        if 'intelligence_permissions' not in self.fields:
            return None
        return Fieldset(
            'Intelligence module access',
            HTML(
                '<div class="form-text mb-2">'
                'Tick the intelligence modules this officer may open. '
                'Untick every box to block intelligence access completely. '
                'Super Administrators always keep access.'
                '</div>'
            ),
            'intelligence_permissions',
        )

    def save(self, commit=True):
        instance = super().save(commit=False)
        if getattr(self, '_can_edit_intelligence', False):
            selected = self.cleaned_data.get('intelligence_permissions') or []
            instance.intelligence_sections = ','.join(
                key for key in INTELLIGENCE_SECTION_KEYS if key in selected
            )
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class UserCreateForm(IntelligencePermissionMixin, UserCreationForm):
    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'role',
                  'badge_number', 'rank', 'phone', 'region', 'district', 'station',
                  'date_joined_force', 'is_active']

    def __init__(self, *args, **kwargs):
        request_user = kwargs.pop('request_user', None)
        super().__init__(*args, **kwargs)
        self._setup_intelligence_permissions(request_user)
        self._scope_location_fields()
        self.helper = FormHelper()
        layout = [
            Row(Column('first_name', css_class='col-md-6'), Column('last_name', css_class='col-md-6')),
            Row(Column('username', css_class='col-md-6'), Column('email', css_class='col-md-6')),
            Row(Column('password1', css_class='col-md-6'), Column('password2', css_class='col-md-6')),
            Row(Column('role', css_class='col-md-4'), Column('badge_number', css_class='col-md-4'), Column('rank', css_class='col-md-4')),
            Row(Column('region', css_class='col-md-4'), Column('district', css_class='col-md-4'), Column('station', css_class='col-md-4')),
            Row(Column('phone', css_class='col-md-6'), Column('date_joined_force', css_class='col-md-6')),
        ]
        fieldset = self._intelligence_fieldset()
        if fieldset is not None:
            layout.append(fieldset)
        layout.extend([
            'is_active',
            Submit('submit', 'Create User', css_class='btn btn-primary'),
        ])
        self.helper.layout = Layout(*layout)


class UserUpdateForm(IntelligencePermissionMixin, UserChangeForm):
    password = None

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'role',
                  'badge_number', 'rank', 'phone', 'region', 'district', 'station',
                  'date_joined_force', 'is_active']

    def __init__(self, *args, **kwargs):
        request_user = kwargs.pop('request_user', None)
        super().__init__(*args, **kwargs)
        self._setup_intelligence_permissions(request_user)
        self._scope_location_fields()
        self.helper = FormHelper()
        layout = [
            Row(Column('first_name', css_class='col-md-6'), Column('last_name', css_class='col-md-6')),
            Row(Column('username', css_class='col-md-6'), Column('email', css_class='col-md-6')),
            Row(Column('role', css_class='col-md-4'), Column('badge_number', css_class='col-md-4'), Column('rank', css_class='col-md-4')),
            Row(Column('region', css_class='col-md-4'), Column('district', css_class='col-md-4'), Column('station', css_class='col-md-4')),
            Row(Column('phone', css_class='col-md-6'), Column('date_joined_force', css_class='col-md-6')),
        ]
        fieldset = self._intelligence_fieldset()
        if fieldset is not None:
            layout.append(fieldset)
        layout.extend([
            'is_active',
            Submit('submit', 'Update User', css_class='btn btn-primary'),
        ])
        self.helper.layout = Layout(*layout)
