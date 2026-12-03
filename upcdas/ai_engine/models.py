from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import District, Region
from crimes.models import CrimeCase


class MLModel(models.Model):
    name = models.CharField(max_length=100)
    version = models.CharField(max_length=50)
    metrics = models.JSONField(default=dict, blank=True)
    trained_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=False)
    file_path = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = ('name', 'version')
        ordering = ['-trained_at', '-id']

    def __str__(self):
        return f"{self.name} v{self.version}"


class RiskScore(models.Model):
    LEVEL_CHOICES = [('low', 'Low'), ('medium', 'Medium'), ('high', 'High'), ('critical', 'Critical')]

    case = models.OneToOneField(CrimeCase, on_delete=models.CASCADE, related_name='risk_score')
    score = models.PositiveSmallIntegerField(validators=[MinValueValidator(0), MaxValueValidator(100)])
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES)
    reasons = models.JSONField(default=list, blank=True)
    model = models.ForeignKey(MLModel, on_delete=models.SET_NULL, null=True, blank=True)
    calculated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.case.case_number}: {self.level} ({self.score})"


class AlertRecipient(models.Model):
    ROLE_CHOICES = [
        ('station_oc', 'Station OC'),
        ('district_commander', 'District Police Commander'),
        ('regional_commander', 'Regional Police Commander'),
        ('national_duty', 'National Duty Officer'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='alert_recipient')
    role = models.CharField(max_length=30, choices=ROLE_CHOICES)
    district = models.ForeignKey(District, on_delete=models.SET_NULL, null=True, blank=True)
    region = models.ForeignKey(Region, on_delete=models.SET_NULL, null=True, blank=True)
    phone = models.CharField(max_length=20)
    active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.user} - {self.get_role_display()}"


class Alert(models.Model):
    TYPE_CHOICES = [
        ('case_risk', 'High/Critical case risk'),
        ('anomaly', 'Crime anomaly'),
        ('hotspot', 'Hotspot alert'),
        ('case_series', 'Multi-district case series'),
        ('biometric', 'Confirmed repeat offender'),
        ('evidence', 'Evidence flag'),
        ('escalation', 'Unacknowledged alert escalation'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('sent', 'Sent'),
        ('delivered', 'Delivered'),
        ('failed', 'Failed'),
        ('acknowledged', 'Acknowledged'),
        ('cancelled', 'Cancelled'),
    ]
    LEVEL_CHOICES = [('medium', 'Medium'), ('high', 'High'), ('critical', 'Critical')]
    PRIORITY_CHOICES = [('routine', 'Routine'), ('priority', 'Priority'), ('urgent', 'Urgent')]

    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, null=True, blank=True, related_name='ai_alerts')
    hotspot = models.ForeignKey('Hotspot', on_delete=models.SET_NULL, null=True, blank=True, related_name='alerts')
    alert_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='pending')
    message = models.CharField(max_length=160)
    priority_score = models.PositiveSmallIntegerField(default=0)
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='routine')
    recipient_role = models.CharField(max_length=30, blank=True)
    rule_factors = models.JSONField(default=list, blank=True)
    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    escalation_level = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-priority_score', '-created_at']


class SMSLog(models.Model):
    STATUS_CHOICES = [('queued', 'Queued'), ('sent', 'Sent'), ('delivered', 'Delivered'), ('failed', 'Failed')]

    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name='sms_logs')
    recipient = models.CharField(max_length=20)
    message = models.CharField(max_length=160)
    provider_message_id = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='queued')
    cost = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    provider_response = models.JSONField(default=dict, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class MOTag(models.Model):
    CATEGORY_CHOICES = [
        ('entry', 'Entry method'),
        ('approach', 'Approach'),
        ('disguise', 'Disguise'),
        ('vehicle', 'Vehicle used'),
        ('victim_type', 'Victim type'),
        ('weapon_family', 'Weapon family'),
    ]

    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=30)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('category', 'code')
        ordering = ['category', 'name']

    def __str__(self):
        return f"{self.get_category_display()}: {self.name}"


class CaseMO(models.Model):
    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='mo_tags')
    tag = models.ForeignKey(MOTag, on_delete=models.CASCADE)

    class Meta:
        unique_together = ('case', 'tag')


class CaseLinkSuggestion(models.Model):
    STATUS_CHOICES = [('pending', 'Pending'), ('confirmed', 'Confirmed'), ('rejected', 'Rejected'), ('more_info', 'More information')]

    case_a = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='link_suggestions_as_a')
    case_b = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='link_suggestions_as_b')
    score = models.PositiveSmallIntegerField(validators=[MinValueValidator(0), MaxValueValidator(100)])
    cosine_score = models.FloatField(default=0)
    nb_probability = models.FloatField(default=0)
    shared_mo = models.JSONField(default=list, blank=True)
    factor_breakdown = models.JSONField(default=dict)
    explanation = models.TextField(blank=True)
    same_gang = models.BooleanField(default=False)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='pending')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    reason = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('case_a', 'case_b')
        ordering = ['-score', '-created_at']

    @property
    def strength(self):
        if self.score >= 85:
            return 'strong'
        if self.score >= 70:
            return 'likely'
        if self.score >= 55:
            return 'possible'
        return 'weak'


class CaseSeries(models.Model):
    title = models.CharField(max_length=200)
    status = models.CharField(max_length=20, default='suggested')
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CaseSeriesMember(models.Model):
    series = models.ForeignKey(CaseSeries, on_delete=models.CASCADE, related_name='members')
    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE)

    class Meta:
        unique_together = ('series', 'case')


class Offender(models.Model):
    GENDER_CHOICES = [('male', 'Male'), ('female', 'Female'), ('unknown', 'Unknown')]
    BAIL_CHOICES = [
        ('not_granted', 'Bail not granted'),
        ('granted', 'Bail granted'),
        ('bond', 'Police bond'),
        ('denied', 'Bail denied'),
        ('escaped', 'Escaped / absconded'),
    ]
    RISK_CHOICES = [('low', 'Low'), ('medium', 'Medium'), ('high', 'High'), ('critical', 'Critical')]

    profile_reference = models.CharField(max_length=50, unique=True)
    full_name = models.CharField(max_length=120, blank=True)
    aliases = models.TextField(blank=True)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, default='unknown')
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    district = models.ForeignKey(District, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='known_offenders')
    wanted = models.BooleanField(default=False)
    dangerous = models.BooleanField(default=False)
    repeat_offender_count = models.PositiveIntegerField(default=0)
    arrest_count = models.PositiveSmallIntegerField(default=0)
    prior_convictions = models.PositiveSmallIntegerField(default=0)
    bail_status = models.CharField(max_length=20, choices=BAIL_CHOICES, default='not_granted')
    last_arrest_date = models.DateField(null=True, blank=True)
    risk_probability = models.FloatField(default=0)
    risk_level = models.CharField(max_length=10, choices=RISK_CHOICES, default='low')
    risk_factors = models.JSONField(default=list, blank=True)
    last_assessed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    prior_cases = models.ManyToManyField(CrimeCase, blank=True, related_name='offender_profiles')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-risk_probability', 'full_name']

    def __str__(self):
        return self.full_name or self.profile_reference


class BiometricTemplate(models.Model):
    TYPE_CHOICES = [('face', 'Face embedding'), ('fingerprint', 'Fingerprint template')]

    offender = models.ForeignKey(Offender, on_delete=models.CASCADE, null=True, blank=True, related_name='templates')
    case = models.ForeignKey(CrimeCase, on_delete=models.SET_NULL, null=True, blank=True, related_name='biometric_templates')
    template_type = models.CharField(max_length=12, choices=TYPE_CHOICES)
    encrypted_template = models.TextField()
    quality_score = models.PositiveSmallIntegerField(default=0)
    retention_until = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class BiometricMatch(models.Model):
    DECISION_CHOICES = [('pending', 'Pending'), ('confirmed', 'Confirmed'), ('new_offender', 'New offender'), ('rejected', 'Rejected')]

    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='biometric_matches')
    candidates = models.JSONField(default=list)
    face_score = models.FloatField(null=True, blank=True)
    fingerprint_score = models.FloatField(null=True, blank=True)
    fused_score = models.FloatField(default=0)
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    decision = models.CharField(max_length=15, choices=DECISION_CHOICES, default='pending')
    confirmed_offender = models.ForeignKey(Offender, on_delete=models.SET_NULL, null=True, blank=True)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Exhibit(models.Model):
    exhibit_id = models.CharField(max_length=40, unique=True)
    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='exhibits')
    exhibit_type = models.CharField(max_length=30)
    description = models.TextField(blank=True)
    qr_code = models.CharField(max_length=255, blank=True)
    storage_location = models.CharField(max_length=255, blank=True)
    collected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    collected_at = models.DateTimeField(null=True, blank=True)
    collection_place = models.CharField(max_length=255, blank=True)
    seal_number = models.CharField(max_length=100, blank=True)
    condition = models.TextField(blank=True)
    file_hash = models.CharField(max_length=64, blank=True)
    lab_status = models.CharField(max_length=30, blank=True)
    lab_result_reference = models.CharField(max_length=100, blank=True)
    disposal_status = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.exhibit_id


class CustodyEvent(models.Model):
    exhibit = models.ForeignKey(Exhibit, on_delete=models.CASCADE, related_name='custody_events')
    from_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    to_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    from_location = models.CharField(max_length=255, blank=True)
    to_location = models.CharField(max_length=255, blank=True)
    transferred_at = models.DateTimeField()
    reason = models.TextField()
    signature_or_pin = models.CharField(max_length=255, blank=True)
    seal_number = models.CharField(max_length=100, blank=True)
    photo = models.ImageField(upload_to='custody_photos/', blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['transferred_at', 'created_at']
        get_latest_by = 'transferred_at'

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Custody events are append-only and cannot be updated.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Custody events are append-only and cannot be deleted.')


class EvidenceFlag(models.Model):
    STATUS_CHOICES = [('open', 'Open'), ('in_progress', 'In progress'), ('resolved', 'Resolved'), ('escalated', 'Escalated')]
    SEVERITY_CHOICES = [('low', 'Low'), ('medium', 'Medium'), ('high', 'High'), ('critical', 'Critical')]

    exhibit = models.ForeignKey(Exhibit, on_delete=models.CASCADE, related_name='flags')
    flag_type = models.CharField(max_length=30)
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES)
    description = models.TextField()
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='open')
    assigned_officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)


class Hotspot(models.Model):
    RISK_CHOICES = [('low', 'Low'), ('medium', 'Medium'), ('high', 'High'), ('critical', 'Critical')]

    region = models.ForeignKey(Region, on_delete=models.CASCADE, related_name='ai_hotspots')
    district = models.ForeignKey(District, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='ai_hotspots')
    period_start = models.DateField()
    period_end = models.DateField()
    geometry = models.JSONField(default=dict)
    center_lat = models.FloatField(null=True, blank=True)
    center_lon = models.FloatField(null=True, blank=True)
    radius_km = models.FloatField(default=2.0)
    size = models.PositiveIntegerField(default=0)
    predicted_count = models.FloatField(default=0)
    risk_score = models.PositiveSmallIntegerField(default=0)
    risk_level = models.CharField(max_length=10, choices=RISK_CHOICES, default='low')
    confidence = models.FloatField(default=0)
    predicted_category = models.ForeignKey(
        'crimes.CrimeCategory', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='hotspot_predictions',
    )
    top_factors = models.JSONField(default=list, blank=True)
    patrol_window = models.CharField(max_length=80, blank=True)
    trend = models.CharField(max_length=20, blank=True)
    model = models.ForeignKey('MLModel', on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-risk_score', '-period_end']


class Forecast(models.Model):
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='crime_forecasts')
    category = models.CharField(max_length=100)
    period = models.DateField()
    forecast = models.FloatField()
    lower_interval = models.FloatField(null=True, blank=True)
    upper_interval = models.FloatField(null=True, blank=True)
    model = models.ForeignKey(MLModel, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CasePrediction(models.Model):
    """Latest offence-type assessment for a recorded case."""

    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='predictions')
    predicted_category = models.ForeignKey(
        'crimes.CrimeCategory', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='case_predictions',
    )
    confidence = models.FloatField(default=0)
    probabilities = models.JSONField(default=list, blank=True)
    features = models.JSONField(default=dict, blank=True)
    base_model = models.CharField(max_length=40, blank=True)
    model = models.ForeignKey(MLModel, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        get_latest_by = 'created_at'


class PredictionExplanation(models.Model):
    METHOD_CHOICES = [('shap', 'SHAP'), ('lime', 'LIME'), ('importance', 'Feature importance')]
    TARGET_CHOICES = [('case', 'Case'), ('district', 'District'), ('hotspot', 'Hotspot'), ('offender', 'Offender')]

    method = models.CharField(max_length=15, choices=METHOD_CHOICES)
    target_type = models.CharField(max_length=15, choices=TARGET_CHOICES)
    target_id = models.PositiveIntegerField(null=True, blank=True)
    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, null=True, blank=True,
                             related_name='explanations')
    district = models.ForeignKey(District, on_delete=models.CASCADE, null=True, blank=True,
                                 related_name='explanations')
    label = models.CharField(max_length=120, blank=True)
    base_value = models.FloatField(null=True, blank=True)
    output_value = models.FloatField(null=True, blank=True)
    top_features = models.JSONField(default=list, blank=True)
    narrative = models.TextField(blank=True)
    model = models.ForeignKey(MLModel, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        get_latest_by = 'created_at'


class PatrolPlan(models.Model):
    PRIORITY_CHOICES = [('low', 'Low'), ('medium', 'Medium'), ('high', 'High')]

    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='patrol_plans')
    day_of_week = models.PositiveSmallIntegerField(default=0)
    hour_start = models.PositiveSmallIntegerField(default=18)
    hour_end = models.PositiveSmallIntegerField(default=22)
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='medium')
    expected_category = models.ForeignKey(
        'crimes.CrimeCategory', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='patrol_plans',
    )
    confidence = models.FloatField(default=0)
    expected_cases = models.FloatField(default=0)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    radius_km = models.FloatField(default=3.0)
    top_factors = models.JSONField(default=list, blank=True)
    rationale = models.TextField(blank=True)
    model = models.ForeignKey(MLModel, on_delete=models.SET_NULL, null=True, blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['day_of_week', 'hour_start', '-confidence']


class CIDBrief(models.Model):
    STATUS_CHOICES = [('draft', 'Draft'), ('final', 'Final')]

    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='briefs')
    title = models.CharField(max_length=200)
    body = models.TextField()
    model_name = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft')
    generated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                     null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        get_latest_by = 'created_at'


class AISettings(models.Model):
    medium_risk_threshold = models.PositiveSmallIntegerField(default=40)
    high_risk_threshold = models.PositiveSmallIntegerField(default=70)
    critical_risk_threshold = models.PositiveSmallIntegerField(default=90)
    link_possible_threshold = models.PositiveSmallIntegerField(default=60)
    link_likely_threshold = models.PositiveSmallIntegerField(default=75)
    link_strong_threshold = models.PositiveSmallIntegerField(default=90)
    link_lookback_days = models.PositiveSmallIntegerField(default=90)
    high_escalation_minutes = models.PositiveSmallIntegerField(default=15)
    critical_escalation_minutes = models.PositiveSmallIntegerField(default=5)
    face_match_threshold = models.FloatField(default=0.75)
    fingerprint_match_threshold = models.FloatField(default=0.90)
    biometric_retention_days = models.PositiveIntegerField(default=365)
    sms_rate_limit_minutes = models.PositiveSmallIntegerField(default=10)
    sms_confidence_weight = models.FloatField(default=0.55)
    sms_severity_weight = models.FloatField(default=0.45)
    hotspot_cell_degrees = models.FloatField(default=0.08)
    hotspot_min_cases = models.PositiveSmallIntegerField(default=3)
    hotspot_top_n = models.PositiveSmallIntegerField(default=25)
    retrain_min_cases = models.PositiveSmallIntegerField(default=120)
    llm_provider = models.CharField(max_length=30, blank=True, default='')
    llm_model = models.CharField(max_length=80, blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Intelligence setting'
        verbose_name_plural = 'Intelligence settings'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        settings_obj, _ = cls.objects.get_or_create(pk=1)
        return settings_obj


class ChatConversation(models.Model):
    KIND_CHOICES = [('direct', 'Direct message'), ('group', 'Group room')]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    name = models.CharField(max_length=80, blank=True)
    direct_key = models.CharField(max_length=80, unique=True, null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name='created_chat_conversations',
    )
    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through='ChatParticipant',
        related_name='chat_conversations',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.name or f'Direct chat {self.pk}'


class ChatParticipant(models.Model):
    conversation = models.ForeignKey(
        ChatConversation, on_delete=models.CASCADE, related_name='memberships',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='chat_memberships',
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['conversation', 'user'], name='unique_chat_participant',
            ),
        ]


class ChatMessage(models.Model):
    conversation = models.ForeignKey(
        ChatConversation, on_delete=models.CASCADE, related_name='messages',
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='sent_chat_messages',
    )
    body = models.TextField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sent_at', 'pk']

    def __str__(self):
        return f'{self.sender} in chat {self.conversation_id}'
