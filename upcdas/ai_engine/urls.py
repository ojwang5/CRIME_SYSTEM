from django.urls import path

from . import views

app_name = 'intelligence'

urlpatterns = [
    path('', views.overview, name='overview'),
    path('cases/', views.case_list, name='case_list'),
    path('cases/<int:pk>/', views.case_detail, name='case_detail'),
    path('cases/<int:pk>/brief/', views.generate_brief, name='generate_brief'),
    path('briefs/<int:pk>/', views.brief_detail, name='brief_detail'),
    path('links/', views.case_linker, name='links'),
    path('links/<int:pk>/review/', views.review_link, name='review_link'),
    path('patrol/', views.patrol_planner, name='patrol'),
    path('offenders/', views.offenders, name='offenders'),
    path('offenders/<int:pk>/', views.offender_detail, name='offender_detail'),
    path('alerts/', views.alerts, name='alerts'),
    path('alerts/<int:pk>/acknowledge/', views.acknowledge_alert, name='acknowledge_alert'),
    path('alerts/<int:pk>/sms/', views.send_alert_sms, name='send_alert_sms'),
    path('sms/yoolasms/callback/', views.yoolasms_delivery_callback, name='yoolasms_callback'),
    path('map-layers/', views.map_layers, name='map_layers'),
    path('assistant/', views.assistant_reply, name='assistant'),
    path('chat/', views.chat_portal, name='chat_portal'),
    path('chat/conversations/', views.chat_create, name='chat_create'),
    path('chat/conversations/<int:conversation_id>/messages/', views.chat_messages, name='chat_messages'),
    path('rebuild/', views.rebuild_analysis, name='rebuild'),
]
