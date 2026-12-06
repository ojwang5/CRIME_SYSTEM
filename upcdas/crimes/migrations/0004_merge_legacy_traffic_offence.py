"""Merge the legacy single traffic offence into the richer traffic catalogue."""
from django.db import migrations


def merge_legacy_offence(apps, schema_editor):
    CrimeCategory = apps.get_model('crimes', 'CrimeCategory')
    Offence = apps.get_model('crimes', 'Offence')
    CrimeCase = apps.get_model('crimes', 'CrimeCase')

    category = CrimeCategory.objects.filter(code='TRF').first()
    if category is None:
        return

    legacy = Offence.objects.filter(
        category=category, name__iexact='Careless driving'
    ).first()
    replacement = Offence.objects.filter(
        category=category, name__iexact='Careless or reckless driving'
    ).first()
    if legacy is None or replacement is None:
        return

    CrimeCase.objects.filter(offence=legacy).update(offence=replacement)
    legacy.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('crimes', '0003_seed_traffic_offences'),
    ]

    operations = [
        migrations.RunPython(merge_legacy_offence, migrations.RunPython.noop),
    ]
