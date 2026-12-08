from django.contrib.auth.models import AbstractUser
from django.db import models


# Intelligence modules a Super Administrator can grant per user.  The keys are
# stored comma-separated in User.intelligence_sections so the permission set is
# easy to read in the admin and does not need a join table.
INTELLIGENCE_SECTIONS = [
    ('overview', 'Intelligence Overview'),
    ('assistant', 'AI Assistant'),
    ('cases', 'Case Assessments'),
    ('links', 'Linked Cases'),
    ('patrol', 'Patrol Planner'),
    ('offenders', 'Repeat Offenders'),
    ('alerts', 'Alert Queue'),
    ('chat', 'AI & Staff Chat'),
]

INTELLIGENCE_SECTION_KEYS = [key for key, _ in INTELLIGENCE_SECTIONS]


def default_intelligence_sections():
    """Existing behaviour: new accounts start with every module enabled.

    A Super Administrator can untick any module (or all of them) on the user
    form.  Starting with everything ticked avoids silently locking existing
    officers out of the intelligence workspace when the field is introduced.
    """
    return ','.join(INTELLIGENCE_SECTION_KEYS)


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
    intelligence_sections = models.CharField(
        max_length=255,
        blank=True,
        default=default_intelligence_sections,
        verbose_name='Intelligence module access',
        help_text='Comma-separated intelligence modules this user may open.',
    )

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

    @property
    def can_manage_users(self):
        return self.role in [self.ROLE_SUPER_ADMIN, self.ROLE_NATIONAL]

    @property
    def intelligence_section_keys(self):
        """The intelligence modules this user may open.

        Super Administrators always see every module.  Everyone else gets the
        modules stored on their account; an empty value means no intelligence
        access at all.
        """
        if self.is_super_admin:
            return set(INTELLIGENCE_SECTION_KEYS)
        return {
            key.strip()
            for key in (self.intelligence_sections or '').split(',')
            if key.strip() in INTELLIGENCE_SECTION_KEYS
        }

    @property
    def can_access_intelligence(self):
        return bool(self.intelligence_section_keys)

    def has_intelligence_section(self, section):
        return section in self.intelligence_section_keys
