from django.urls import path
from . import views

app_name = 'reports'

urlpatterns = [
    path('', views.report_index, name='index'),
    path('csv/', views.export_csv, name='export_csv'),
    path('excel/', views.export_excel, name='export_excel'),
    path('pdf/', views.export_pdf, name='export_pdf'),
    path('monthly/', views.monthly_summary, name='monthly_summary'),
]
