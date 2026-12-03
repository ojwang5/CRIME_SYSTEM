from django.urls import path

from .views import (
    AlertListView, CaseLinkListView, CasePredictionView, FoundationStatusView,
    HotspotListView, MapLayerView, OffenderListView, PatrolPlanListView,
)

urlpatterns = [
    path('foundation/', FoundationStatusView.as_view(), name='ai-foundation-status'),
    path('hotspots/', HotspotListView.as_view(), name='ai-hotspots'),
    path('patrol-plans/', PatrolPlanListView.as_view(), name='ai-patrol-plans'),
    path('offenders/', OffenderListView.as_view(), name='ai-offenders'),
    path('alerts/', AlertListView.as_view(), name='ai-alerts'),
    path('links/', CaseLinkListView.as_view(), name='ai-links'),
    path('cases/<int:pk>/prediction/', CasePredictionView.as_view(), name='ai-case-prediction'),
    path('map-layers/', MapLayerView.as_view(), name='ai-map-layers'),
]
