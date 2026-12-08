from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ai_engine.models import (
    Alert, CaseLinkSuggestion, CasePrediction, CIDBrief, Hotspot, Offender,
    PatrolPlan, PredictionExplanation,
)
from ai_engine.services.scoping import has_intelligence_section, scoped_cases

from .serializers import (
    AlertSerializer, CaseLinkSuggestionSerializer, CasePredictionSerializer,
    CIDBriefSerializer, HotspotSerializer, OffenderSerializer,
    PatrolPlanSerializer, PredictionExplanationSerializer,
)


class IntelligenceSectionMixin:
    """Reject API calls for intelligence modules the officer cannot open."""

    intelligence_sections = ()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not has_intelligence_section(request.user, *self.intelligence_sections):
            raise PermissionDenied('Not available for this account.')


class FoundationStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({'status': 'ok', 'phase': 1})


def _hotspots(user):
    qs = Hotspot.objects.select_related('region', 'district', 'predicted_category')
    if user.is_regional:
        return qs.filter(region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return qs.filter(district_id=user.station.district_id) if user.station_id else qs.none()
    return qs


def _plans(user):
    qs = PatrolPlan.objects.select_related('district', 'district__region', 'expected_category')
    if user.is_regional:
        return qs.filter(district__region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return qs.filter(district_id=user.station.district_id) if user.station_id else qs.none()
    return qs


def _offenders(user):
    qs = Offender.objects.select_related('district')
    if user.is_regional:
        return qs.filter(district__region_id=user.region_id) if user.region_id else qs.none()
    if user.is_district:
        return qs.filter(district_id=user.district_id) if user.district_id else qs.none()
    if user.is_station_registrar:
        return qs.filter(district_id=user.station.district_id) if user.station_id else qs.none()
    return qs


def _links(user):
    cases = scoped_cases(user)
    return CaseLinkSuggestion.objects.filter(
        case_a__in=cases,
    ).select_related('case_a', 'case_b') | CaseLinkSuggestion.objects.filter(
        case_b__in=cases,
    ).select_related('case_a', 'case_b')


class HotspotListView(IntelligenceSectionMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = HotspotSerializer
    pagination_class = None
    intelligence_sections = ('overview', 'patrol')

    def get_queryset(self):
        return _hotspots(self.request.user).order_by('-risk_score')


class PatrolPlanListView(IntelligenceSectionMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = PatrolPlanSerializer
    pagination_class = None
    intelligence_sections = ('patrol',)

    def get_queryset(self):
        return _plans(self.request.user).order_by('day_of_week', 'hour_start')


class OffenderListView(IntelligenceSectionMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OffenderSerializer
    pagination_class = None
    intelligence_sections = ('offenders',)

    def get_queryset(self):
        return _offenders(self.request.user).order_by('-risk_probability')


class AlertListView(IntelligenceSectionMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = AlertSerializer
    pagination_class = None
    intelligence_sections = ('alerts',)

    def get_queryset(self):
        cases = scoped_cases(self.request.user)
        hotspots = _hotspots(self.request.user)
        qs = Alert.objects.filter(case__in=cases) | Alert.objects.filter(hotspot__in=hotspots)
        status = self.request.GET.get('status')
        if status:
            qs = qs.filter(status=status)
        return qs.order_by('-priority_score')


class CaseLinkListView(IntelligenceSectionMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = CaseLinkSuggestionSerializer
    pagination_class = None
    intelligence_sections = ('links',)

    def get_queryset(self):
        return _links(self.request.user).order_by('-score')[:200]


class CasePredictionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not has_intelligence_section(request.user, 'cases'):
            return Response({'detail': 'Not available for this account.'}, status=403)
        cases = scoped_cases(request.user)
        if not cases.filter(pk=pk).exists():
            return Response({'detail': 'Case not found in your area.'}, status=404)
        prediction = CasePrediction.objects.filter(case_id=pk).select_related(
            'predicted_category'
        ).first()
        if prediction is None:
            return Response({'detail': 'This case has not been assessed yet.'}, status=404)
        explanations = PredictionExplanation.objects.filter(case_id=pk)
        briefs = CIDBrief.objects.filter(case_id=pk)
        return Response({
            'prediction': CasePredictionSerializer(prediction).data,
            'shap': PredictionExplanationSerializer(
                explanations.filter(method='shap').first()
            ).data if explanations.filter(method='shap').exists() else None,
            'lime': PredictionExplanationSerializer(
                explanations.filter(method='lime').first()
            ).data if explanations.filter(method='lime').exists() else None,
            'briefs': CIDBriefSerializer(briefs, many=True).data,
        })


class MapLayerView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not has_intelligence_section(request.user, 'overview', 'patrol'):
            return Response({'detail': 'Not available for this account.'}, status=403)
        hotspots = _hotspots(request.user).order_by('-risk_score')[:60]
        plans = _plans(request.user).filter(priority__in=['high', 'medium'])[:100]
        return Response({
            'hotspots': HotspotSerializer(hotspots, many=True).data,
            'plans': PatrolPlanSerializer(plans, many=True).data,
        })
