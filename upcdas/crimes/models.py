from django.db import models
from django.conf import settings
from core.models import Region, District, PoliceStation
import uuid


class CrimeCategory(models.Model):
    SEVERITY_LOW = 'low'
    SEVERITY_MEDIUM = 'medium'
    SEVERITY_HIGH = 'high'
    SEVERITY_CRITICAL = 'critical'
    SEVERITY_CHOICES = [
        (SEVERITY_LOW, 'Low'),
        (SEVERITY_MEDIUM, 'Medium'),
        (SEVERITY_HIGH, 'High'),
        (SEVERITY_CRITICAL, 'Critical'),
    ]

    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=10, unique=True, blank=True)
    description = models.TextField(blank=True)
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default=SEVERITY_MEDIUM)
    order = models.PositiveSmallIntegerField(
        default=0,
        help_text='Display order, following the APP 111 Crime-by-Crime sections.',
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'Crime Offence'
        verbose_name_plural = 'Crime Offences'

    def __str__(self):
        return self.name


class Offence(models.Model):
    category = models.ForeignKey(CrimeCategory, on_delete=models.CASCADE, related_name='offences')
    name = models.CharField(max_length=150)
    penal_code = models.CharField(max_length=30, blank=True)
    number = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text='APP 111 Crime-by-Crime serial number.',
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ['category__order', 'number', 'name']
        verbose_name = 'Crime Category'
        verbose_name_plural = 'Crime Categories'

    def __str__(self):
        return f"{self.name} ({self.category.name})"


class CrimeCase(models.Model):
    TIME_BAND_CHOICES = [
        ('night', 'Night (20:00-05:59)'),
        ('morning', 'Morning (06:00-11:59)'),
        ('afternoon', 'Afternoon (12:00-16:59)'),
        ('evening', 'Evening (17:00-19:59)'),
    ]
    WEAPON_TYPE_CHOICES = [
        ('none', 'No weapon'),
        ('firearm', 'Firearm'),
        ('blade', 'Blade or knife'),
        ('blunt', 'Blunt object'),
        ('explosive', 'Explosive'),
        ('other', 'Other'),
    ]

    STATUS_OPEN = 'open'
    STATUS_ACTIVE = 'active'
    STATUS_PENDING = 'pending'
    STATUS_COURT = 'court'
    STATUS_CLOSED = 'closed'
    STATUS_APPEALED = 'appealed'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Open'),
        (STATUS_ACTIVE, 'Under Investigation'),
        (STATUS_PENDING, 'Pending'),
        (STATUS_COURT, 'Before Court'),
        (STATUS_CLOSED, 'Closed / Disposed'),
        (STATUS_APPEALED, 'Appealed'),
    ]

    GENDER_CHOICES = [
        ('male', 'Male'),
        ('female', 'Female'),
        ('unknown', 'Unknown'),
    ]

    case_number = models.CharField(max_length=30, unique=True, editable=False)
    station = models.ForeignKey(PoliceStation, on_delete=models.CASCADE, related_name='crime_cases')
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='crime_cases')
    region = models.ForeignKey(Region, on_delete=models.CASCADE, related_name='crime_cases')
    category = models.ForeignKey(CrimeCategory, on_delete=models.CASCADE, related_name='crime_cases')
    offence = models.ForeignKey(Offence, on_delete=models.SET_NULL, null=True, blank=True, related_name='crime_cases')

    date_reported = models.DateField()
    date_occurred = models.DateField()
    time_occurred = models.TimeField(null=True, blank=True)
    time_of_day = models.CharField(max_length=12, choices=TIME_BAND_CHOICES, blank=True)
    weapon_type = models.CharField(max_length=12, choices=WEAPON_TYPE_CHOICES, default='none')
    month = models.PositiveSmallIntegerField(editable=False)
    year = models.PositiveSmallIntegerField(editable=False)

    # Victim
    victim_name = models.CharField(max_length=100, blank=True)
    victim_gender = models.CharField(max_length=10, choices=GENDER_CHOICES, default='unknown')
    victim_age = models.PositiveSmallIntegerField(null=True, blank=True)
    victim_occupation = models.CharField(max_length=100, blank=True)
    victim_contact = models.CharField(max_length=30, blank=True)
    victim_nationality = models.CharField(max_length=50, default='Ugandan')

    # Suspect
    suspect_name = models.CharField(max_length=100, blank=True)
    suspect_gender = models.CharField(max_length=10, choices=GENDER_CHOICES, default='unknown')
    suspect_age = models.PositiveSmallIntegerField(null=True, blank=True)
    suspect_description = models.TextField(blank=True)
    suspect_arrested = models.BooleanField(default=False)

    # Location
    village = models.CharField(max_length=100, blank=True)
    parish = models.CharField(max_length=100, blank=True)
    sub_county = models.CharField(max_length=100, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)

    # Investigation
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=STATUS_OPEN)
    investigating_officer = models.CharField(max_length=100, blank=True)
    investigating_officer_rank = models.CharField(max_length=50, blank=True)
    narrative = models.TextField(blank=True, verbose_name='Case Narrative / Description')
    witnesses = models.TextField(blank=True)

    # Property
    property_lost = models.TextField(blank=True)
    property_value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    property_recovered = models.BooleanField(default=False)

    # Court
    charged_in_court = models.BooleanField(default=False)
    court_outcome = models.CharField(max_length=100, blank=True)
    convicted = models.BooleanField(default=False)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name='reported_cases'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date_reported', '-created_at']
        verbose_name = 'Crime Case'
        verbose_name_plural = 'Crime Cases'

    def save(self, *args, **kwargs):
        if not self.case_number:
            import random, string
            prefix = f"UPF-{self.date_reported.year}-" if self.date_reported else "UPF-"
            suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
            self.case_number = prefix + suffix
        self.month = self.date_reported.month
        self.year = self.date_reported.year
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.case_number} – {self.category.name}"

    @property
    def is_resolved(self):
        return self.status in [self.STATUS_CLOSED]

    @property
    def severity_color(self):
        colors = {
            'open': 'danger',
            'active': 'warning',
            'pending': 'info',
            'court': 'primary',
            'closed': 'success',
            'appealed': 'secondary',
        }
        return colors.get(self.status, 'secondary')

    @property
    def day_of_week(self):
        """0=Monday .. 6=Sunday, derived from the occurrence date."""
        d = self.date_occurred or self.date_reported
        return d.weekday() if d else None

    @property
    def day_of_week_name(self):
        names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
        day = self.day_of_week
        return names[day] if day is not None and 0 <= day <= 6 else ''


class Evidence(models.Model):
    EVIDENCE_TYPE_CHOICES = [
        ('image', 'Image / Photo'),
        ('video', 'Video'),
        ('audio', 'Audio'),
        ('document', 'Document'),
        ('fingerprint', 'Fingerprint Record'),
        ('other', 'Other'),
    ]
    case = models.ForeignKey(CrimeCase, on_delete=models.CASCADE, related_name='evidence')
    evidence_type = models.CharField(max_length=20, choices=EVIDENCE_TYPE_CHOICES)
    title = models.CharField(max_length=100)
    file = models.FileField(upload_to='evidence/%Y/%m/')
    description = models.TextField(blank=True)
    collected_by = models.CharField(max_length=100, blank=True)
    collected_at = models.DateTimeField(null=True, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Evidence'
        verbose_name_plural = 'Evidence'

    def __str__(self):
        return f"{self.title} – {self.case.case_number}"
