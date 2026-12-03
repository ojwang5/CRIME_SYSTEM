from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    ROLE_SUPER_ADMIN = 'super_admin'
    ROLE_NATIONAL = 'national_officer'
    ROLE_REGIONAL = 'regional_officer'
    ROLE_DISTRICT = 'district_officer'
    ROLE_STATION = 'station_registrar'
    ROLE_INTELLIGENCE = 'intelligence'

    ROLE_CHOICES = [
        (ROLE_SUPER_ADMIN, 'Super Administrator'),
        (ROLE_NATIONAL, 'National Crime Officer'),
        (ROLE_REGIONAL, 'Regional Crime Officer'),
        (ROLE_DISTRICT, 'District Crime Officer'),
        (ROLE_STATION, 'Station Crime Registrar'),
        (ROLE_INTELLIGENCE, 'Intelligence Officer'),
    ]

    role = models.CharField(max_length=30, choices=ROLE_CHOICES, default=ROLE_STATION)
    phone = models.CharField(max_length=20, blank=True)
    badge_number = models.CharField(max_length=20, blank=True)
    rank = models.CharField(max_length=50, blank=True)
    region = models.ForeignKey(
        'core.Region', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='officers'
    )
    district = models.ForeignKey(
        'core.District', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='officers'
    )
    station = models.ForeignKey(
        'core.PoliceStation', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='officers'
    )
    profile_picture = models.ImageField(upload_to='profiles/', blank=True)
    date_joined_force = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'User'
        verbose_name_plural = 'Users'

    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.get_role_display()})"

    @property
    def is_super_admin(self):
        return self.role == self.ROLE_SUPER_ADMIN

    @property
    def is_national(self):
        return self.role == self.ROLE_NATIONAL

    @property
    def is_regional(self):
        return self.role == self.ROLE_REGIONAL

    @property
    def is_district(self):
        return self.role == self.ROLE_DISTRICT

    @property
    def is_station_registrar(self):
        return self.role == self.ROLE_STATION

    @property
    def is_intelligence(self):
        return self.role == self.ROLE_INTELLIGENCE

    @property
    def can_manage(self):
        return self.role in [self.ROLE_SUPER_ADMIN, self.ROLE_NATIONAL]

    @property
    def can_enter_crime(self):
        return self.role in [self.ROLE_DISTRICT, self.ROLE_STATION, self.ROLE_SUPER_ADMIN]
