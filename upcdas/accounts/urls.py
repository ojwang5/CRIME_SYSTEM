from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/',                  views.login_view,                  name='login'),
    path('logout/',                 views.logout_view,                 name='logout'),
    path('profile/',                views.profile_view,                name='profile'),
    path('password-change/',        views.password_change_view,        name='password_change'),
    path('users/',                  views.UserListView.as_view(),      name='user_list'),
    path('users/create/',           views.UserCreateView.as_view(),    name='user_create'),
    path('users/<int:pk>/edit/',    views.UserUpdateView.as_view(),    name='user_edit'),
    path('users/<int:pk>/',         views.UserDetailView.as_view(),    name='user_detail'),
    path('ajax/districts/',         views.districts_by_region,         name='districts_by_region'),
    path('ajax/stations/',          views.stations_by_area,            name='stations_by_area'),
]
