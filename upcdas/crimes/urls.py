from django.urls import path
from . import views

app_name = 'crimes'

urlpatterns = [
    # Categories
    path('categories/', views.CategoryListView.as_view(), name='category_list'),
    path('categories/create/', views.CategoryCreateView.as_view(), name='category_create'),
    path('categories/<int:pk>/edit/', views.CategoryUpdateView.as_view(), name='category_edit'),
    # Cases
    path('cases/', views.CrimeCaseListView.as_view(), name='case_list'),
    path('cases/create/', views.CrimeCaseCreateView.as_view(), name='case_create'),
    path('cases/<int:pk>/', views.CrimeCaseDetailView.as_view(), name='case_detail'),
    path('cases/<int:pk>/edit/', views.CrimeCaseUpdateView.as_view(), name='case_edit'),
    path('cases/<int:case_pk>/evidence/', views.add_evidence, name='add_evidence'),
    # Map
    path('map/', views.crime_map, name='crime_map'),
]
