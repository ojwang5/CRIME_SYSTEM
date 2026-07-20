from django.urls import path
from . import views

app_name = 'analytics'

urlpatterns = [
    path('dashboard/', views.dashboard, name='dashboard'),
    path('regional/', views.regional_stats, name='regional_stats'),
    path('districts/', views.district_stats, name='district_stats'),
    path('trends/', views.crime_trends, name='crime_trends'),
]
