"""Tests for CSV/XLSX bulk uploads and the PDF letterhead export."""
import csv
import io
from datetime import date

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from core.models import District, PoliceStation, Region
from crimes.models import CrimeCase, CrimeCategory, Offence

User = get_user_model()


class BulkImportTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='bulk-admin',
            password='test-pass',
            role=User.ROLE_SUPER_ADMIN,
            is_staff=True,
            is_superuser=True,
        )
        self.region = Region.objects.create(name='Central', code='CTR')
        self.district = District.objects.create(
            name='Kampala', region=self.region, code='KAM'
        )
        self.station = PoliceStation.objects.create(
            name='Kampala District Headquarters',
            code='PS-KLA-HQ',
            station_type='district_hq',
            district=self.district,
            region=self.region,
            latitude=0.3476,
            longitude=32.5825,
        )
        self.category, _ = CrimeCategory.objects.get_or_create(
            code='TRF',
            defaults={'name': 'Traffic Offence', 'severity': 'low'},
        )
        self.offence, _ = Offence.objects.get_or_create(
            category=self.category,
            name='Speeding (exceeding posted speed limits)',
            defaults={'penal_code': 'TRSA S.40'},
        )
        self.client.force_login(self.user)

    # ── helpers ───────────────────────────────────────────────────────────────
    def _csv_upload(self, headers, rows, name='upload.csv'):
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(headers)
        writer.writerows(rows)
        return SimpleUploadedFile(
            name,
            buffer.getvalue().encode('utf-8'),
            content_type='text/csv',
        )

    def _xlsx_upload(self, headers, rows, name='upload.xlsx'):
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
        output = io.BytesIO()
        workbook.save(output)
        return SimpleUploadedFile(
            name,
            output.getvalue(),
            content_type=(
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            ),
        )

    def _case_headers(self):
        return [
            'Date Reported', 'Date Occurred', 'Station', 'Offence', 'Category',
            'Victim Name', 'Suspect Arrested', 'Latitude', 'Longitude',
        ]

    def _case_row(self, overrides=None):
        row = [
            '2026-01-15', '2026-01-14', 'Kampala District Headquarters',
            'Traffic Offence', 'Speeding (exceeding posted speed limits)',
            'John Okello', 'Yes', '0.3476', '32.5825',
        ]
        for index, value in (overrides or {}).items():
            row[index] = value
        return row

    # ── case uploads ──────────────────────────────────────────────────────────
    def test_case_csv_upload_creates_case_and_infers_location(self):
        upload = self._csv_upload(self._case_headers(), [self._case_row()])
        response = self.client.post(
            reverse('crimes:case_bulk_upload'),
            {'file': upload},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(CrimeCase.objects.count(), 1)
        case = CrimeCase.objects.get()
        self.assertEqual(case.station, self.station)
        self.assertEqual(case.district, self.district)
        self.assertEqual(case.region, self.region)
        self.assertEqual(case.category, self.category)
        self.assertEqual(case.offence, self.offence)
        self.assertTrue(case.case_number.startswith('UPF-2026-'))
        self.assertTrue(case.suspect_arrested)

    def test_case_xlsx_upload_creates_case(self):
        upload = self._xlsx_upload(
            self._case_headers(), [self._case_row({5: 'Mary Nakato'})]
        )
        response = self.client.post(
            reverse('crimes:case_bulk_upload'),
            {'file': upload},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(CrimeCase.objects.count(), 1)
        self.assertEqual(CrimeCase.objects.get().victim_name, 'Mary Nakato')

    def test_bad_row_does_not_discard_valid_rows(self):
        valid = self._case_row()
        invalid = self._case_row({2: 'Station That Does Not Exist'})
        upload = self._csv_upload(self._case_headers(), [valid, invalid])
        response = self.client.post(
            reverse('crimes:case_bulk_upload'),
            {'file': upload},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(CrimeCase.objects.count(), 1)
        result = response.context['result']
        self.assertEqual(result['created'], 1)
        self.assertEqual(len(result['errors']), 1)
        self.assertIn('was not found', result['errors'][0][1])

    def test_case_upload_rejects_duplicate_case_number(self):
        existing = CrimeCase.objects.create(
            case_number='UPF-2026-ABC123',
            station=self.station,
            district=self.district,
            region=self.region,
            category=self.category,
            offence=self.offence,
            date_reported=date(2026, 1, 1),
            date_occurred=date(2026, 1, 1),
        )
        headers = ['Case Number'] + self._case_headers()
        row = ['UPF-2026-ABC123'] + self._case_row()
        upload = self._csv_upload(headers, [row])

        response = self.client.post(
            reverse('crimes:case_bulk_upload'), {'file': upload}, follow=True
        )
        self.assertEqual(CrimeCase.objects.count(), 1)
        self.assertEqual(len(response.context['result']['errors']), 1)
        self.assertTrue(CrimeCase.objects.filter(pk=existing.pk).exists())

    # ── offence catalogue uploads ─────────────────────────────────────────────
    def test_category_upload_creates_and_updates(self):
        headers = ['Name', 'Code', 'Severity', 'Active']
        upload = self._csv_upload(
            headers,
            [
                ['Cyber Crime', 'CYB', 'high', 'Yes'],
                ['Traffic Offence', 'TRF', 'critical', 'Yes'],
            ],
        )
        response = self.client.post(
            reverse('crimes:category_bulk_upload'),
            {'file': upload, 'update_existing': 'on'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(CrimeCategory.objects.filter(code='CYB').exists())
        self.assertEqual(CrimeCategory.objects.get(code='TRF').severity, 'critical')
        self.assertEqual(response.context['result']['created'], 1)
        self.assertEqual(response.context['result']['updated'], 1)

    def test_category_upload_skips_existing_without_update_flag(self):
        upload = self._csv_upload(
            ['Name', 'Severity'], [['Traffic Offence', 'critical']]
        )
        response = self.client.post(
            reverse('crimes:category_bulk_upload'), {'file': upload}, follow=True
        )

        self.assertEqual(response.context['result']['skipped'], 1)
        self.assertEqual(CrimeCategory.objects.get(code='TRF').severity, 'low')

    def test_specific_offence_upload_creates_charge(self):
        upload = self._csv_upload(
            ['Offence', 'Name', 'Penal Code', 'Description'],
            [['Traffic Offence', 'Driving under the influence', 'TRSA S.44', 'DUI']],
        )
        response = self.client.post(
            reverse('crimes:offence_bulk_upload'), {'file': upload}, follow=True
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['result']['created'], 1)
        self.assertTrue(
            Offence.objects.filter(
                category=self.category, name='Driving under the influence'
            ).exists()
        )

    def test_offence_upload_rejects_unknown_parent(self):
        upload = self._csv_upload(
            ['Offence', 'Name'], [['Unknown Offence', 'Some charge']]
        )
        response = self.client.post(
            reverse('crimes:offence_bulk_upload'), {'file': upload}, follow=True
        )

        self.assertEqual(response.context['result']['created'], 0)
        self.assertEqual(len(response.context['result']['errors']), 1)
        self.assertIn('was not found', response.context['result']['errors'][0][1])

    # ── templates ─────────────────────────────────────────────────────────────
    def test_excel_template_downloads_with_reference_sheets(self):
        response = self.client.get(
            reverse('crimes:case_bulk_template') + '?format=xlsx'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertTrue(response.content.startswith(b'PK'))

        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(response.content), read_only=True)
        self.assertIn('Cases', workbook.sheetnames)
        self.assertIn('Instructions', workbook.sheetnames)
        self.assertIn('Stations', workbook.sheetnames)
        workbook.close()

    def test_csv_template_downloads(self):
        response = self.client.get(reverse('crimes:offence_bulk_template') + '?format=csv')
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response['Content-Type'])
        text = response.content.decode('utf-8-sig')
        self.assertIn('Offence,Name,Penal Code,Description', text)

    # ── PDF export ────────────────────────────────────────────────────────────
    def test_pdf_export_returns_pdf_with_letterhead(self):
        CrimeCase.objects.create(
            station=self.station,
            district=self.district,
            region=self.region,
            category=self.category,
            offence=self.offence,
            date_reported=date(2026, 1, 15),
            date_occurred=date(2026, 1, 14),
            investigating_officer='IP Okello Richard',
        )
        response = self.client.get(reverse('reports:export_pdf'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))
        self.assertGreater(len(response.content), 1000)
