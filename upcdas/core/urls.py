from django.urls import path
from . import views

app_name = 'core'

urlpatterns = [
    # Regions
    path('regions/', views.RegionListView.as_view(), name='region_list'),
    path('regions/create/', views.RegionCreateView.as_view(), name='region_create'),
    path('regions/<int:pk>/edit/', views.RegionUpdateView.as_view(), name='region_edit'),
    # Districts
    path('districts/', views.DistrictListView.as_view(), name='district_list'),
    path('districts/create/', views.DistrictCreateView.as_view(), name='district_create'),
    path('districts/<int:pk>/edit/', views.DistrictUpdateView.as_view(), name='district_edit'),
    # Stations
    path('stations/', views.StationListView.as_view(), name='station_list'),
    path('stations/create/', views.StationCreateView.as_view(), name='station_create'),
    path('stations/<int:pk>/edit/', views.StationUpdateView.as_view(), name='station_edit'),
    path('stations/<int:pk>/', views.StationDetailView.as_view(), name='station_detail'),
]
