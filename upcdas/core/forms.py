from django import forms
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Submit, Row, Column
from .models import Region, District, PoliceStation


class RegionForm(forms.ModelForm):
    class Meta:
        model = Region
        fields = ['name', 'code', 'headquarters']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('name', css_class='col-md-6'), Column('code', css_class='col-md-3'), Column('headquarters', css_class='col-md-3')),
            Submit('submit', 'Save Region', css_class='btn btn-primary'),
        )


class DistrictForm(forms.ModelForm):
    class Meta:
        model = District
        fields = ['name', 'region', 'code', 'population', 'area_sqkm']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('name', css_class='col-md-6'), Column('region', css_class='col-md-6')),
            Row(Column('code', css_class='col-md-4'), Column('population', css_class='col-md-4'), Column('area_sqkm', css_class='col-md-4')),
            Submit('submit', 'Save District', css_class='btn btn-primary'),
        )


class PoliceStationForm(forms.ModelForm):
    class Meta:
        model = PoliceStation
        fields = ['name', 'code', 'station_type', 'district', 'region',
                  'officer_in_charge', 'address', 'telephone', 'email',
                  'latitude', 'longitude', 'established_date', 'is_active']
        widgets = {
            'established_date': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('name', css_class='col-md-6'), Column('code', css_class='col-md-3'), Column('station_type', css_class='col-md-3')),
            Row(Column('region', css_class='col-md-6'), Column('district', css_class='col-md-6')),
            Row(Column('officer_in_charge', css_class='col-md-6'), Column('telephone', css_class='col-md-3'), Column('email', css_class='col-md-3')),
            'address',
            Row(Column('latitude', css_class='col-md-4'), Column('longitude', css_class='col-md-4'), Column('established_date', css_class='col-md-4')),
            'is_active',
            Submit('submit', 'Save Station', css_class='btn btn-primary'),
        )
