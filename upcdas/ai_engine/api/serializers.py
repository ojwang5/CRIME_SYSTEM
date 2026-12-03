from rest_framework import serializers

from ai_engine.models import (
    AISettings, Alert, CaseLinkSuggestion, CasePrediction, CIDBrief, Exhibit,
    Forecast, Hotspot, Offender, PatrolPlan, PredictionExplanation,
)


class AlertSerializer(serializers.ModelSerializer):
    class Meta:
        model = Alert
        fields = '__all__'
        read_only_fields = ('status', 'acknowledged_by', 'acknowledged_at', 'escalation_level')


class ExhibitSerializer(serializers.ModelSerializer):
    class Meta:
        model = Exhibit
        fields = '__all__'


class HotspotSerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(source='district.name', read_only=True, default='')
    region_name = serializers.CharField(source='region.name', read_only=True, default='')
    category_name = serializers.CharField(
        source='predicted_category.name', read_only=True, default=''
    )

    class Meta:
        model = Hotspot
        fields = '__all__'


class ForecastSerializer(serializers.ModelSerializer):
    class Meta:
        model = Forecast
        fields = '__all__'


class AISettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = AISettings
        fields = '__all__'
        read_only_fields = ('id',)


class CasePredictionSerializer(serializers.ModelSerializer):
    case_number = serializers.CharField(source='case.case_number', read_only=True)
    predicted_category_name = serializers.CharField(
        source='predicted_category.name', read_only=True, default=''
    )

    class Meta:
        model = CasePrediction
        fields = '__all__'


class PredictionExplanationSerializer(serializers.ModelSerializer):
    class Meta:
        model = PredictionExplanation
        fields = '__all__'


class PatrolPlanSerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(source='district.name', read_only=True, default='')
    region_name = serializers.CharField(
        source='district.region.name', read_only=True, default=''
    )
    category_name = serializers.CharField(
        source='expected_category.name', read_only=True, default=''
    )

    class Meta:
        model = PatrolPlan
        fields = '__all__'


class OffenderSerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(source='district.name', read_only=True, default='')

    class Meta:
        model = Offender
        fields = '__all__'


class CaseLinkSuggestionSerializer(serializers.ModelSerializer):
    case_a_number = serializers.CharField(source='case_a.case_number', read_only=True)
    case_b_number = serializers.CharField(source='case_b.case_number', read_only=True)

    class Meta:
        model = CaseLinkSuggestion
        fields = '__all__'


class CIDBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = CIDBrief
        fields = '__all__'
