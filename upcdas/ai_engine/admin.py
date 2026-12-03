from django.contrib import admin

from .models import (
    AISettings, Alert, AlertRecipient, BiometricMatch, BiometricTemplate,
    CaseLinkSuggestion, CaseMO, CaseSeries, CaseSeriesMember, CustodyEvent,
    EvidenceFlag, Exhibit, Forecast, Hotspot, MLModel, MOTag, Offender,
    RiskScore, SMSLog,
)


@admin.register(AISettings)
class AISettingsAdmin(admin.ModelAdmin):
    list_display = ('medium_risk_threshold', 'high_risk_threshold', 'critical_risk_threshold', 'link_strong_threshold')

    def has_add_permission(self, request):
        return not AISettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MLModel)
class MLModelAdmin(admin.ModelAdmin):
    list_display = ('name', 'version', 'is_active', 'trained_at')
    list_filter = ('is_active', 'name')
    search_fields = ('name', 'version')


@admin.register(RiskScore)
class RiskScoreAdmin(admin.ModelAdmin):
    list_display = ('case', 'score', 'level', 'model', 'calculated_at')
    list_filter = ('level',)
    search_fields = ('case__case_number',)


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ('id', 'case', 'alert_type', 'level', 'status', 'escalation_level', 'created_at')
    list_filter = ('alert_type', 'level', 'status')
    search_fields = ('case__case_number', 'message')


@admin.register(SMSLog)
class SMSLogAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'provider_message_id', 'status', 'cost', 'created_at')
    list_filter = ('status',)
    search_fields = ('recipient', 'provider_message_id')


admin.site.register(AlertRecipient)
admin.site.register(MOTag)
admin.site.register(CaseMO)
admin.site.register(CaseLinkSuggestion)
admin.site.register(CaseSeries)
admin.site.register(CaseSeriesMember)
admin.site.register(Offender)
admin.site.register(BiometricTemplate)
admin.site.register(BiometricMatch)
admin.site.register(Exhibit)


@admin.register(CustodyEvent)
class CustodyEventAdmin(admin.ModelAdmin):
    readonly_fields = ('exhibit', 'from_user', 'to_user', 'from_location', 'to_location',
                       'transferred_at', 'reason', 'signature_or_pin', 'seal_number',
                       'photo', 'created_by', 'created_at')
    list_display = ('exhibit', 'transferred_at', 'from_location', 'to_location')

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        return {}


admin.site.register(EvidenceFlag)
admin.site.register(Hotspot)
admin.site.register(Forecast)
