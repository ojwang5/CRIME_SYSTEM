from django.urls import path
from . import views, views_bulk

app_name = 'crimes'

urlpatterns = [
    # Offences (super admin)
    path('offences/', views.OffenceListView.as_view(), name='offence_list'),
    path('offences/create/', views.OffenceCreateView.as_view(), name='offence_create'),
    path('offences/bulk-upload/', views_bulk.offence_bulk_upload, name='offence_bulk_upload'),
    path('offences/bulk-template/', views_bulk.offence_bulk_template, name='offence_bulk_template'),
    path('offences/<int:pk>/edit/', views.OffenceUpdateView.as_view(), name='offence_edit'),
    path('offences/<int:pk>/delete/', views.OffenceDeleteView.as_view(), name='offence_delete'),
    # Categories
    path('categories/', views.CategoryListView.as_view(), name='category_list'),
    path('categories/create/', views.CategoryCreateView.as_view(), name='category_create'),
    path('categories/bulk-upload/', views_bulk.category_bulk_upload, name='category_bulk_upload'),
    path('categories/bulk-template/', views_bulk.category_bulk_template, name='category_bulk_template'),
    path('categories/<int:pk>/edit/', views.CategoryUpdateView.as_view(), name='category_edit'),
    # Cases
    path('cases/', views.CrimeCaseListView.as_view(), name='case_list'),
    path('cases/create/', views.CrimeCaseCreateView.as_view(), name='case_create'),
    path('cases/bulk-upload/', views_bulk.case_bulk_upload, name='case_bulk_upload'),
    path('cases/bulk-template/', views_bulk.case_bulk_template, name='case_bulk_template'),
    path('cases/<int:pk>/', views.CrimeCaseDetailView.as_view(), name='case_detail'),
    path('cases/<int:pk>/edit/', views.CrimeCaseUpdateView.as_view(), name='case_edit'),
    path('cases/<int:case_pk>/evidence/', views.add_evidence, name='add_evidence'),
    # Map
    path('map/', views.crime_map, name='crime_map'),
]
