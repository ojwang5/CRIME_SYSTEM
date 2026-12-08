from pathlib import Path

from django import forms
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Submit, Row, Column, Fieldset, HTML
from . import bulk_import
from .models import CrimeCategory, Offence, CrimeCase, Evidence


class CrimeCategoryForm(forms.ModelForm):
    class Meta:
        model = CrimeCategory
        fields = ['name', 'code', 'description', 'severity', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('name', css_class='col-md-6'), Column('code', css_class='col-md-3'), Column('severity', css_class='col-md-3')),
            'description',
            'is_active',
            Submit('submit', 'Save Offence', css_class='btn btn-primary'),
        )


class CrimeCaseForm(forms.ModelForm):
    mo_tags = forms.ModelMultipleChoiceField(
        queryset=None,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Modus operandi tags',
    )

    class Meta:
        model = CrimeCase
        fields = [
            'station', 'district', 'region', 'category', 'offence',
            'date_reported', 'date_occurred', 'time_occurred',
            'time_of_day', 'weapon_type',
            'victim_name', 'victim_gender', 'victim_age', 'victim_occupation', 'victim_contact', 'victim_nationality',
            'suspect_name', 'suspect_gender', 'suspect_age', 'suspect_description', 'suspect_arrested',
            'village', 'parish', 'sub_county', 'latitude', 'longitude',
            'status', 'investigating_officer', 'investigating_officer_rank',
            'narrative', 'witnesses',
            'property_lost', 'property_value', 'property_recovered',
            'charged_in_court', 'court_outcome', 'convicted',
        ]
        widgets = {
            'date_reported': forms.DateInput(attrs={'type': 'date'}),
            'date_occurred': forms.DateInput(attrs={'type': 'date'}),
            'time_occurred': forms.TimeInput(attrs={'type': 'time'}),
            'narrative': forms.Textarea(attrs={'rows': 4}),
            'witnesses': forms.Textarea(attrs={'rows': 3}),
            'suspect_description': forms.Textarea(attrs={'rows': 3}),
            'property_lost': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        from ai_engine.models import MOTag
        from core.access import scope_districts, scope_regions, scope_stations
        from core.models import District, PoliceStation, Region

        self.fields['mo_tags'].queryset = MOTag.objects.filter(is_active=True).order_by('category', 'name')
        if self.instance.pk:
            self.fields['mo_tags'].initial = MOTag.objects.filter(case_mo__case=self.instance)
        if user:
            # Never offer locations outside the officer's area of responsibility.
            self.fields['region'].queryset = scope_regions(
                Region.objects.all(), user,
            )
            self.fields['district'].queryset = scope_districts(
                District.objects.select_related('region'), user,
            )
            self.fields['station'].queryset = scope_stations(
                PoliceStation.objects.select_related('district', 'region'), user,
            )
            if not self.instance.pk:
                if user.station_id:
                    self.fields['station'].initial = user.station
                    self.fields['district'].initial = user.district
                    self.fields['region'].initial = user.region
                elif user.district_id:
                    self.fields['district'].initial = user.district
                    self.fields['region'].initial = user.district.region
                elif user.region_id:
                    self.fields['region'].initial = user.region

        self.helper = FormHelper()
        self.helper.layout = Layout(
            Fieldset('📍 Location Details',
                Row(Column('region', css_class='col-md-4'), Column('district', css_class='col-md-4'), Column('station', css_class='col-md-4')),
                Row(Column('village', css_class='col-md-4'), Column('parish', css_class='col-md-4'), Column('sub_county', css_class='col-md-4')),
                Row(Column('latitude', css_class='col-md-6'), Column('longitude', css_class='col-md-6')),
            ),
            Fieldset('🔴 Crime Details',
                Row(Column('category', css_class='col-md-6'), Column('offence', css_class='col-md-6')),
                Row(Column('date_reported', css_class='col-md-4'), Column('date_occurred', css_class='col-md-4'), Column('time_occurred', css_class='col-md-4')),
                Row(Column('time_of_day', css_class='col-md-6'), Column('weapon_type', css_class='col-md-6')),
                Row(Column('status', css_class='col-md-4'), Column('investigating_officer', css_class='col-md-4'), Column('investigating_officer_rank', css_class='col-md-4')),
                'narrative',
            ),
            Fieldset('👤 Victim Information',
                Row(Column('victim_name', css_class='col-md-4'), Column('victim_gender', css_class='col-md-2'), Column('victim_age', css_class='col-md-2'), Column('victim_nationality', css_class='col-md-4')),
                Row(Column('victim_occupation', css_class='col-md-6'), Column('victim_contact', css_class='col-md-6')),
            ),
            Fieldset('🎭 Suspect Information',
                Row(Column('suspect_name', css_class='col-md-4'), Column('suspect_gender', css_class='col-md-2'), Column('suspect_age', css_class='col-md-2'), Column('suspect_arrested', css_class='col-md-4')),
                'suspect_description',
            ),
            Fieldset('🧩 Modus Operandi',
                'mo_tags',
            ),
            Fieldset('⚖️ Legal & Property',
                'witnesses',
                Row(Column('property_lost', css_class='col-md-8'), Column('property_value', css_class='col-md-2'), Column('property_recovered', css_class='col-md-2')),
                Row(Column('charged_in_court', css_class='col-md-3'), Column('convicted', css_class='col-md-3'), Column('court_outcome', css_class='col-md-6')),
            ),
            HTML('<hr>'),
            Submit('submit', 'Save Crime Case', css_class='btn btn-danger btn-lg'),
        )

    def clean(self):
        cleaned = super().clean()
        station = cleaned.get('station')
        district = cleaned.get('district')
        region = cleaned.get('region')

        if station is not None:
            if district is not None and district.pk != station.district_id:
                self.add_error('district', 'The district must match the selected police station.')
            if region is not None and region.pk != station.region_id:
                self.add_error('region', 'The region must match the selected police station.')
            # Keep the three location levels consistent even if the browser
            # sent stale values.
            cleaned['district'] = station.district
            cleaned['region'] = station.region
        elif district is not None and region is not None and district.region_id != region.pk:
            self.add_error('region', 'The region must match the selected district.')

        return cleaned

    def save(self, commit=True):
        from ai_engine.models import CaseMO
        case = super().save(commit=commit)
        if commit:
            selected_tags = self.cleaned_data['mo_tags']
            CaseMO.objects.filter(case=case).exclude(tag__in=selected_tags).delete()
            existing_ids = set(CaseMO.objects.filter(case=case).values_list('tag_id', flat=True))
            CaseMO.objects.bulk_create([
                CaseMO(case=case, tag=tag)
                for tag in selected_tags
                if tag.pk not in existing_ids
            ], ignore_conflicts=True)
        return case


class EvidenceForm(forms.ModelForm):
    class Meta:
        model = Evidence
        fields = ['evidence_type', 'title', 'file', 'description', 'collected_by', 'collected_at']
        widgets = {
            'collected_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('evidence_type', css_class='col-md-4'), Column('title', css_class='col-md-8')),
            'file',
            'description',
            Row(Column('collected_by', css_class='col-md-6'), Column('collected_at', css_class='col-md-6')),
            Submit('submit', 'Upload Evidence', css_class='btn btn-primary'),
        )


class OffenceForm(forms.ModelForm):
    class Meta:
        model = Offence
        fields = ['category', 'name', 'penal_code', 'description']
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Terminology swap label (DB field name preserved)
        self.fields['category'].label = 'Offence'

        self.helper = FormHelper()
        self.helper.layout = Layout(
            Row(Column('category', css_class='col-md-6'), Column('penal_code', css_class='col-md-6')),
            'name',
            'description',
            Submit('submit', 'Save Category', css_class='btn btn-primary px-4'),
        )


class BulkUploadForm(forms.Form):
    file = forms.FileField(
        label='CSV or Excel file',
        widget=forms.ClearableFileInput(attrs={'accept': '.csv,.xlsx,.xlsm'}),
        help_text='Upload a .csv, .xlsx or .xlsm file. Download the template below if you need the exact columns.',
    )

    def clean_file(self):
        upload = self.cleaned_data['file']
        suffix = Path(upload.name or '').suffix.lower()
        if suffix not in {'.csv', '.xlsx', '.xlsm'}:
            raise forms.ValidationError('Use a .csv, .xlsx or .xlsm file.')
        if upload.size > bulk_import.MAX_UPLOAD_BYTES:
            raise forms.ValidationError(
                f'The file is larger than '
                f'{bulk_import.MAX_UPLOAD_BYTES // (1024 * 1024)} MB. Split it into smaller files.'
            )
        return upload


class BulkUploadWithUpdateForm(BulkUploadForm):
    update_existing = forms.BooleanField(
        required=False,
        initial=False,
        label='Update existing records',
        help_text='When ticked, rows that match an existing record are updated instead of skipped.',
    )


class CaseFilterForm(forms.Form):
    q = forms.CharField(required=False, label='Search', widget=forms.TextInput(attrs={'placeholder': 'Case number, victim, suspect...'}))
    region = forms.ModelChoiceField(queryset=None, required=False, empty_label='All Regions')
    district = forms.ModelChoiceField(queryset=None, required=False, empty_label='All Districts')
    category = forms.ModelChoiceField(queryset=None, required=False, empty_label='All Offences')
    status = forms.ChoiceField(choices=[('', 'All Statuses')] + CrimeCase.STATUS_CHOICES, required=False)
    year = forms.IntegerField(required=False, min_value=2000, max_value=2099)
    month = forms.IntegerField(required=False, min_value=1, max_value=12)

    def __init__(self, *args, **kwargs):
        from core.access import scope_districts, scope_regions
        from core.models import Region, District

        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        regions = Region.objects.all()
        districts = District.objects.select_related('region').all()
        if user is not None:
            regions = scope_regions(regions, user)
            districts = scope_districts(districts, user)
        self.fields['region'].queryset = regions
        self.fields['district'].queryset = districts
        self.fields['category'].queryset = CrimeCategory.objects.filter(is_active=True)
