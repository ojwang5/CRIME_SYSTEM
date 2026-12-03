"""Train the intelligence models and refresh the stored analysis."""
from __future__ import annotations

import warnings

from django.core.management.base import BaseCommand, CommandError

from ai_engine.services.intelligence import run_pipeline
from crimes.models import CrimeCase

# SHAP's parallel helper triggers this advisory on every tree explainer call;
# it is noise from a dependency, not something this project controls.
warnings.filterwarnings('ignore', category=UserWarning, module='sklearn.utils.parallel')


class Command(BaseCommand):
    help = (
        'Train the offence, hotspot, patrol, linkage and repeat-offender models, '
        'then refresh the stored predictions, hotspots, plans, links and alerts.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--district', type=str, default='',
            help='Train on a single district (by exact name) instead of the whole country.',
        )
        parser.add_argument(
            '--region', type=str, default='',
            help='Train on a single region (by exact name).',
        )
        parser.add_argument(
            '--explain-limit', type=int, default=12,
            help='How many recent cases should receive cached SHAP/LIME explanations. 0 disables.',
        )
        parser.add_argument(
            '--min-cases', type=int, default=60,
            help='Abort when fewer than this many cases are available.',
        )

    def handle(self, *args, **options):
        qs = CrimeCase.objects.select_related(
            'category', 'district', 'region', 'station', 'offence',
        ).order_by('date_occurred', 'pk')

        if options['district']:
            qs = qs.filter(district__name=options['district'])
        if options['region']:
            qs = qs.filter(region__name=options['region'])

        cases = list(qs)
        if len(cases) < options['min_cases']:
            raise CommandError(
                f'Only {len(cases)} cases available; {options["min_cases"]} are required. '
                'Run "python manage.py seed_data --cases 1500" first.'
            )

        self.stdout.write(self.style.MIGRATE_HEADING(
            f'Analysing {len(cases)} case records'
        ))
        try:
            summary = run_pipeline(
                cases,
                explain_limit=options['explain_limit'],
                progress=lambda message: self.stdout.write(f'  · {message}'),
            )
        except ValueError as exc:
            raise CommandError(str(exc))

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('Analysis refreshed'))
        self.stdout.write(f'  Cases scored          {summary.get("scored_cases", 0)}')
        self.stdout.write(f'  Explanations cached   {summary.get("explanations", 0)}')
        self.stdout.write(f'  Hotspots              {summary.get("hotspots", 0)}')
        self.stdout.write(f'  Patrol plans          {summary.get("patrol_plans", 0)}')
        self.stdout.write(f'  Offender profiles     {summary.get("offenders", 0)}')
        self.stdout.write(f'  Linked case pairs     {summary.get("links", 0)}')
        self.stdout.write(f'  Alerts queued         {summary.get("alerts", 0)}')

        metrics = summary.get('case_metrics') or {}
        if metrics:
            accuracy = metrics.get('accuracy')
            top3 = metrics.get('top3_accuracy')
            self.stdout.write('')
            self.stdout.write('Offence model')
            if accuracy is not None:
                self.stdout.write(f'  Accuracy              {accuracy * 100:.1f}%')
            if top3 is not None:
                self.stdout.write(f'  Top-3 accuracy        {top3 * 100:.1f}%')
            self.stdout.write(f'  Classes               {metrics.get("classes", 0)}')

        hotspot_metrics = summary.get('hotspot_metrics') or {}
        if hotspot_metrics:
            self.stdout.write('Hotspot model')
            self.stdout.write(f'  Mean absolute error   {hotspot_metrics.get("mae", 0):.2f} cases')
