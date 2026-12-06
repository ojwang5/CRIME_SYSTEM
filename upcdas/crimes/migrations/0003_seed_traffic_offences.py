"""Populate the full set of traffic offences used by the Uganda Police.

The original seed only created one example under the ``Traffic Offence``
category.  This data migration makes every chargeable traffic offence
available to the case-entry form, bulk uploads and reports.
"""
from django.db import migrations

TRAFFIC_OFFENCES = [
    ('Speeding (exceeding posted speed limits)', 'TRSA S.40'),
    ('Careless or reckless driving', 'TRSA S.42'),
    ('Driving under the influence (DUI) of alcohol or drugs', 'TRSA S.44'),
    ('Using a mobile phone while driving', 'TRSA S.41'),
    ('Careless overtaking or failing to keep left', 'TRSA S.43'),
    ('Disobeying traffic lights, road signs or police directions', 'TRSA S.45'),
    ('Blocking zebra crossings, bicycle lanes or road junctions', 'TRSA S.46'),
    ('Littering or causing pollution from a vehicle', 'NEA S.55'),
    ('Driving without a valid driving permit', 'TRSA S.34'),
    ('Riding without a valid rider permit', 'TRSA S.35'),
    ('Not wearing a seatbelt', 'TRSA S.39'),
    ('Riding without a crash helmet or not fastened properly', 'TRSA S.38'),
    ('Carrying excess passengers', 'TRSA S.37'),
    ('Using an unlicensed or uninsured vehicle', 'TRSA S.28 / MVA S.4'),
    ('Driving a vehicle in a Dangerous Mechanical Condition (DMC)', 'TRSA S.30'),
    ('Dangerous loading or overloading cargo', 'TRSA S.31'),
    ('Tampering with or obscuring number plates', 'TRSA S.32'),
    ('Lacking mandatory safety equipment (triangles/reflectors)', 'TRSA S.33'),
    ('Violating commercial route charts', 'TRSA S.47'),
]


def seed_traffic_offences(apps, schema_editor):
    CrimeCategory = apps.get_model('crimes', 'CrimeCategory')
    Offence = apps.get_model('crimes', 'Offence')

    category = CrimeCategory.objects.filter(code='TRF').first()
    if category is None:
        category = CrimeCategory.objects.filter(name__iexact='Traffic Offence').first()
    if category is None:
        category = CrimeCategory.objects.create(
            name='Traffic Offence',
            code='TRF',
            severity='low',
            description=(
                'Road traffic and safety offences under the Traffic and Road '
                'Safety Act and related laws.'
            ),
            is_active=True,
        )

    for name, penal_code in TRAFFIC_OFFENCES:
        Offence.objects.update_or_create(
            category=category,
            name=name,
            defaults={
                'penal_code': penal_code,
                'description': f'{name} recorded under the Traffic and Road Safety Act.',
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ('crimes', '0002_alter_crimecategory_options_alter_offence_options_and_more'),
    ]

    operations = [
        migrations.RunPython(seed_traffic_offences, migrations.RunPython.noop),
    ]
