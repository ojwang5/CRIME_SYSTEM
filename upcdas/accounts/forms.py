from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm, UserChangeForm
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Submit, Row, Column, Field
from .models import User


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


class UserCreateForm(UserCreationForm):
    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'role',
                  'badge_number', 'rank', 'phone', 'region', 'district', 'station',
                  'date_joined_force', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('first_name', css_class='col-md-6'), Column('last_name', css_class='col-md-6')),
            Row(Column('username', css_class='col-md-6'), Column('email', css_class='col-md-6')),
            Row(Column('password1', css_class='col-md-6'), Column('password2', css_class='col-md-6')),
            Row(Column('role', css_class='col-md-4'), Column('badge_number', css_class='col-md-4'), Column('rank', css_class='col-md-4')),
            Row(Column('region', css_class='col-md-4'), Column('district', css_class='col-md-4'), Column('station', css_class='col-md-4')),
            Row(Column('phone', css_class='col-md-6'), Column('date_joined_force', css_class='col-md-6')),
            'is_active',
            Submit('submit', 'Create User', css_class='btn btn-primary'),
        )


class UserUpdateForm(UserChangeForm):
    password = None

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'role',
                  'badge_number', 'rank', 'phone', 'region', 'district', 'station',
                  'date_joined_force', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('first_name', css_class='col-md-6'), Column('last_name', css_class='col-md-6')),
            Row(Column('username', css_class='col-md-6'), Column('email', css_class='col-md-6')),
            Row(Column('role', css_class='col-md-4'), Column('badge_number', css_class='col-md-4'), Column('rank', css_class='col-md-4')),
            Row(Column('region', css_class='col-md-4'), Column('district', css_class='col-md-4'), Column('station', css_class='col-md-4')),
            Row(Column('phone', css_class='col-md-6'), Column('date_joined_force', css_class='col-md-6')),
            'is_active',
            Submit('submit', 'Update User', css_class='btn btn-primary'),
        )
