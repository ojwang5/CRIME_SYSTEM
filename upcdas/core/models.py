from django.conf import settings
from django.db import models


class ActivityLog(models.Model):
    ACTION_LOGIN = 'login'
    ACTION_LOGOUT = 'logout'
    ACTION_CREATE = 'create'
    ACTION_UPDATE = 'update'
    ACTION_DELETE = 'delete'
    ACTION_VIEW = 'view'
    ACTION_EXPORT = 'export'
    ACTION_UPLOAD = 'upload'
    ACTION_OTHER = 'other'

    ACTION_CHOICES = [
        (ACTION_LOGIN, 'Login'),
        (ACTION_LOGOUT, 'Logout'),
        (ACTION_CREATE, 'Create'),
        (ACTION_UPDATE, 'Update'),
        (ACTION_DELETE, 'Delete'),
        (ACTION_VIEW, 'View'),
        (ACTION_EXPORT, 'Export'),
        (ACTION_UPLOAD, 'Upload'),
        (ACTION_OTHER, 'Other'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='activity_logs'
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES, default=ACTION_OTHER)
    module = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    object_id = models.PositiveIntegerField(null=True, blank=True)
    object_repr = models.CharField(max_length=200, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Activity Log'
        verbose_name_plural = 'Activity Logs'

    def __str__(self):
        return f"{self.user} – {self.get_action_display()} – {self.module}"


class Region(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=10, unique=True)
    headquarters = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def total_cases(self):
        return self.crime_cases.count()


class District(models.Model):
    name = models.CharField(max_length=100)
    region = models.ForeignKey(Region, on_delete=models.CASCADE, related_name='districts')
    code = models.CharField(max_length=10, blank=True)
    population = models.PositiveIntegerField(null=True, blank=True)
    area_sqkm = models.FloatField(null=True, blank=True, verbose_name='Area (sq km)')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        unique_together = ['name', 'region']

    def __str__(self):
        return f"{self.name} ({self.region.name})"

    def total_cases(self):
        return self.crime_cases.count()


class County(models.Model):
    name = models.CharField(max_length=100)
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='counties')

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Counties'

    def __str__(self):
        return f"{self.name} – {self.district.name}"


class SubCounty(models.Model):
    name = models.CharField(max_length=100)
    county = models.ForeignKey(County, on_delete=models.CASCADE, related_name='sub_counties')

    class Meta:
        ordering = ['name']
        verbose_name = 'Sub County'
        verbose_name_plural = 'Sub Counties'

    def __str__(self):
        return f"{self.name} – {self.county.name}"


class PoliceStation(models.Model):
    STATION_TYPE_CHOICES = [
        ('regional_hq', 'Regional Headquarters'),
        ('district_hq', 'District Headquarters'),
        ('divisional', 'Divisional Police Station'),
        ('police_post', 'Police Post'),
    ]
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20, unique=True)
    station_type = models.CharField(max_length=20, choices=STATION_TYPE_CHOICES, default='divisional')
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='stations')
    region = models.ForeignKey(Region, on_delete=models.CASCADE, related_name='stations')
    officer_in_charge = models.CharField(max_length=100, blank=True)
    address = models.TextField(blank=True)
    telephone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    established_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.code})"

    def total_cases(self):
        return self.crime_cases.count()
