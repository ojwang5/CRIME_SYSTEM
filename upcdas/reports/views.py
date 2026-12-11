"""Report generation views – PDF, Excel, CSV."""
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.db.models import Count
from django.utils import timezone
from crimes.models import CrimeCase, CrimeCategory
from core.access import scope_cases, scope_districts, scope_regions
from core.models import Region, District, PoliceStation, ActivityLog
from core.services import log_activity
import csv
import io


def _apply_filters(request):
    qs = CrimeCase.objects.select_related(
        'category', 'offence', 'district', 'region', 'station',
    )
    # Reports must never expose records outside the officer's area.
    qs = scope_cases(qs, request.user)
    year = request.GET.get('year', timezone.now().year)
    month = request.GET.get('month', '')
    region_id = request.GET.get('region', '')
    district_id = request.GET.get('district', '')
    category_id = request.GET.get('category', '')
    status = request.GET.get('status', '')

    if year:
        qs = qs.filter(year=year)
    if month:
        qs = qs.filter(month=month)
    if region_id:
        qs = qs.filter(region_id=region_id)
    if district_id:
        qs = qs.filter(district_id=district_id)
    if category_id:
        qs = qs.filter(category_id=category_id)
    if status:
        qs = qs.filter(status=status)
    return qs


@login_required
def report_index(request):
    current_year = timezone.now().year
    return render(request, 'reports/index.html', {
        'regions': scope_regions(Region.objects.all(), request.user),
        'districts': scope_districts(
            District.objects.select_related('region'), request.user,
        ),
        'categories': CrimeCategory.objects.filter(is_active=True),
        'status_choices': CrimeCase.STATUS_CHOICES,
        'current_year': current_year,
        'years': range(2015, current_year + 1),
    })


@login_required
def export_csv(request):
    qs = _apply_filters(request)
    response = HttpResponse(content_type='text/csv')
    filename = f"upcdas_crime_report_{timezone.now().strftime('%Y%m%d_%H%M')}.csv"
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    log_activity(
        request, ActivityLog.ACTION_EXPORT,
        f'Exported CSV report with {qs.count()} records',
        module='reports',
    )

    writer = csv.writer(response)
    writer.writerow([
        'Case Number', 'Offence', 'Category', 'Region', 'District', 'Station',
        'Date Reported', 'Date Occurred', 'Status',
        'Victim Name', 'Victim Gender', 'Victim Age',
        'Suspect Name', 'Suspect Arrested',
        'Investigating Officer', 'Narrative',
        'Village', 'Parish', 'Sub County',
        'Latitude', 'Longitude',
        'Property Lost', 'Property Value', 'Property Recovered',
        'Charged in Court', 'Convicted',
    ])
    for case in qs:
        writer.writerow([
            case.case_number, case.category.name,
            case.offence.name if case.offence else '',
            case.region.name, case.district.name, case.station.name,
            case.date_reported, case.date_occurred, case.get_status_display(),
            case.victim_name, case.get_victim_gender_display(), case.victim_age or '',
            case.suspect_name, 'Yes' if case.suspect_arrested else 'No',
            case.investigating_officer, case.narrative,
            case.village, case.parish, case.sub_county,
            case.latitude or '', case.longitude or '',
            case.property_lost, case.property_value or '',
            'Yes' if case.property_recovered else 'No',
            'Yes' if case.charged_in_court else 'No',
            'Yes' if case.convicted else 'No',
        ])
    return response


@login_required
def export_excel(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    qs = _apply_filters(request)
    wb = Workbook()

    # ── Sheet 1: Crime Cases ───────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Crime Cases"
    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(fill_type='solid', fgColor='1B3A6B')
    center = Alignment(horizontal='center', vertical='center')

    headers = [
        'Case Number', 'Offence', 'Region', 'District', 'Station',
        'Date Reported', 'Date Occurred', 'Month', 'Year', 'Status',
        'Victim Name', 'Victim Gender', 'Victim Age',
        'Suspect Name', 'Suspect Arrested',
        'Officer', 'Village', 'Latitude', 'Longitude',
    ]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center

    for row_idx, case in enumerate(qs, 2):
        ws.append([
            case.case_number, case.category.name,
            case.region.name, case.district.name, case.station.name,
            case.date_reported, case.date_occurred, case.month, case.year,
            case.get_status_display(),
            case.victim_name, case.get_victim_gender_display(), case.victim_age,
            case.suspect_name, case.suspect_arrested,
            case.investigating_officer, case.village,
            case.latitude, case.longitude,
        ])
        if row_idx % 2 == 0:
            for col in range(1, len(headers) + 1):
                ws.cell(row=row_idx, column=col).fill = PatternFill(fill_type='solid', fgColor='EEF2FF')

    for col in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(col)].auto_size = True

    # ── Sheet 2: Summary by Offence ───────────────────────────────────────────
    ws2 = wb.create_sheet("By Offence")
    ws2.append(['Offence', 'Total Cases', 'Open', 'Closed', 'Arrested'])
    ws2.row_dimensions[1].height = 20
    for col in range(1, 6):
        cell = ws2.cell(row=1, column=col)
        cell.font = header_font
        cell.fill = header_fill

    cat_stats = qs.values('category__name').annotate(
        total=Count('id'),
        open_count=Count('id', filter=__import__('django.db.models', fromlist=['Q']).Q(status='open')),
        closed_count=Count('id', filter=__import__('django.db.models', fromlist=['Q']).Q(status='closed')),
        arrested_count=Count('id', filter=__import__('django.db.models', fromlist=['Q']).Q(suspect_arrested=True)),
    ).order_by('-total')
    for stat in cat_stats:
        ws2.append([stat['category__name'], stat['total'], stat['open_count'], stat['closed_count'], stat['arrested_count']])

    # ── Sheet 3: Summary by District ──────────────────────────────────────────
    ws3 = wb.create_sheet("By District")
    ws3.append(['District', 'Region', 'Total Cases'])
    for col in range(1, 4):
        cell = ws3.cell(row=1, column=col)
        cell.font = header_font
        cell.fill = header_fill
    dist_stats = qs.values('district__name', 'region__name').annotate(total=Count('id')).order_by('-total')
    for stat in dist_stats:
        ws3.append([stat['district__name'], stat['region__name'], stat['total']])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"upcdas_crime_report_{timezone.now().strftime('%Y%m%d_%H%M')}.xlsx"
    response = HttpResponse(
        output.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    log_activity(
        request, ActivityLog.ACTION_EXPORT,
        f'Exported Excel report with {qs.count()} records',
        module='reports',
    )
    return response


def _describe_report_filters(request):
    """Return a human-readable summary of the filters used for an export."""
    month_names = ['January', 'February', 'March', 'April', 'May', 'June',
                   'July', 'August', 'September', 'October', 'November', 'December']
    parts = []

    year = request.GET.get('year') or timezone.now().year
    if year:
        parts.append(f'Year {year}')

    month = request.GET.get('month')
    if month:
        try:
            parts.append(month_names[int(month) - 1])
        except (ValueError, IndexError):
            parts.append(f'Month {month}')

    region_id = request.GET.get('region')
    if region_id:
        name = Region.objects.filter(pk=region_id).values_list('name', flat=True).first()
        parts.append(f'Region: {name or region_id}')

    district_id = request.GET.get('district')
    if district_id:
        name = District.objects.filter(pk=district_id).values_list('name', flat=True).first()
        parts.append(f'District: {name or district_id}')

    category_id = request.GET.get('category')
    if category_id:
        name = CrimeCategory.objects.filter(pk=category_id).values_list('name', flat=True).first()
        parts.append(f'Offence: {name or category_id}')

    status = request.GET.get('status')
    if status:
        parts.append(f'Status: {dict(CrimeCase.STATUS_CHOICES).get(status, status)}')

    return ' • '.join(parts) if parts else 'All records'


@login_required
def export_pdf(request):
    from pathlib import Path

    from django.conf import settings
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable
    from reportlab.lib.units import cm

    qs = _apply_filters(request)
    buffer = io.BytesIO()
    page_size = landscape(A4)
    page_width, page_height = page_size
    doc = SimpleDocTemplate(
        buffer, pagesize=page_size,
        rightMargin=1*cm, leftMargin=1*cm,
        topMargin=3.3*cm, bottomMargin=1.4*cm
    )

    logo_path = Path(settings.BASE_DIR) / 'static' / 'img' / 'cid_logo.jpg'

    def draw_letterhead(canvas, document):
        """Draw the CID logo, force letterhead and page footer on every page."""
        canvas.saveState()

        # Logo (skip gracefully if the file is missing or unreadable)
        if logo_path.exists():
            try:
                canvas.drawImage(
                    str(logo_path), 1 * cm, page_height - 2.8 * cm,
                    width=2.1 * cm, height=2.1 * cm,
                    preserveAspectRatio=True, mask='auto',
                )
            except Exception:
                pass

        text_x = 3.5 * cm
        canvas.setFillColor(colors.HexColor('#1B3A6B'))
        canvas.setFont('Helvetica-Bold', 15)
        canvas.drawString(text_x, page_height - 1.55 * cm, 'UGANDA POLICE FORCE')

        canvas.setFillColor(colors.HexColor('#44546A'))
        canvas.setFont('Helvetica-Bold', 9.5)
        canvas.drawString(text_x, page_height - 2.08 * cm,
                          'Criminal Investigations Directorate (CID)')
        canvas.setFont('Helvetica', 9)
        canvas.drawString(text_x, page_height - 2.48 * cm,
                          'CDCAS – Crime Data Collection & Analytic System')

        canvas.setStrokeColor(colors.HexColor('#1B3A6B'))
        canvas.setLineWidth(1.6)
        canvas.line(1 * cm, page_height - 2.95 * cm, page_width - 1 * cm, page_height - 2.95 * cm)
        canvas.setStrokeColor(colors.HexColor('#D4A017'))
        canvas.setLineWidth(0.8)
        canvas.line(1 * cm, page_height - 3.0 * cm, page_width - 1 * cm, page_height - 3.0 * cm)

        # Footer
        canvas.setStrokeColor(colors.HexColor('#C9D1E0'))
        canvas.setLineWidth(0.5)
        canvas.line(1 * cm, 1.05 * cm, page_width - 1 * cm, 1.05 * cm)
        canvas.setFillColor(colors.HexColor('#5A6B85'))
        canvas.setFont('Helvetica', 7.5)
        canvas.drawString(
            1 * cm, 0.68 * cm,
            'CDCAS • Uganda Police Force • Criminal Investigations Directorate • Confidential',
        )
        canvas.drawRightString(
            page_width - 1 * cm, 0.68 * cm,
            f'Page {document.page}',
        )
        canvas.restoreState()

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('Title', parent=styles['Title'],
                                  fontSize=18, textColor=colors.HexColor('#1B3A6B'),
                                  spaceAfter=6)
    subtitle_style = ParagraphStyle('Sub', parent=styles['Normal'],
                                     fontSize=10, textColor=colors.grey, spaceAfter=12)

    elements = []
    elements.append(Paragraph("Crime Data Report", title_style))
    elements.append(Paragraph(
        f"Generated: {timezone.now().strftime('%d %B %Y %H:%M')} | "
        f"Total Records: {qs.count()}",
        subtitle_style
    ))
    elements.append(Paragraph(
        f"<b>Filters:</b> {_describe_report_filters(request)}",
        styles['Normal']
    ))
    elements.append(Spacer(1, 0.4*cm))
    elements.append(HRFlowable(width='100%', thickness=2, color=colors.HexColor('#1B3A6B')))
    elements.append(Spacer(1, 0.4*cm))

    # Summary table
    cat_stats = list(qs.values('category__name').annotate(total=Count('id')).order_by('-total')[:10])
    summary_data = [['Crime Offence', 'Cases']]
    for stat in cat_stats:
        summary_data.append([stat['category__name'], str(stat['total'])])

    summary_table = Table(summary_data, colWidths=[10*cm, 3*cm])
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1B3A6B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#EEF2FF')]),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.lightgrey),
        ('ALIGN', (1, 0), (1, -1), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(Paragraph("Top Crime Offences", styles['Heading2']))
    elements.append(summary_table)
    elements.append(Spacer(1, 0.6*cm))

    # Cases table (limited to 200 for PDF)
    case_data = [['Case No.', 'Offence', 'District', 'Date', 'Status', 'Officer']]
    for case in qs[:200]:
        case_data.append([
            case.case_number[:15],
            case.category.name[:20],
            case.district.name[:15],
            case.date_reported.strftime('%d/%m/%Y'),
            case.get_status_display()[:15],
            (case.investigating_officer or '')[:20],
        ])

    col_widths = [4*cm, 5*cm, 4*cm, 3*cm, 4*cm, 5*cm]
    cases_table = Table(case_data, colWidths=col_widths, repeatRows=1)
    cases_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#C0392B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#FFF5F5')]),
        ('GRID', (0, 0), (-1, -1), 0.3, colors.lightgrey),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))

    elements.append(Paragraph(f"Crime Cases (showing up to 200 of {qs.count()})", styles['Heading2']))
    elements.append(cases_table)
    elements.append(Spacer(1, 0.7*cm))
    elements.append(HRFlowable(width='100%', thickness=0.6, color=colors.HexColor('#C9D1E0')))
    elements.append(Spacer(1, 0.25*cm))
    elements.append(Paragraph(
        "Prepared by the Uganda Police Force – Criminal Investigations Directorate (CID). "
        "This report is generated from the CDCAS database and is intended for official use only.",
        subtitle_style
    ))

    doc.build(elements, onFirstPage=draw_letterhead, onLaterPages=draw_letterhead)
    buffer.seek(0)
    filename = f"upcdas_report_{timezone.now().strftime('%Y%m%d_%H%M')}.pdf"
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    log_activity(
        request, ActivityLog.ACTION_EXPORT,
        f'Exported PDF report with {qs.count()} records',
        module='reports',
    )
    return response


@login_required
def monthly_summary(request):
    year = int(request.GET.get('year', timezone.now().year))
    region_id = request.GET.get('region')
    qs = scope_cases(CrimeCase.objects.filter(year=year), request.user)
    if region_id:
        qs = qs.filter(region_id=region_id)

    month_names = ['January', 'February', 'March', 'April', 'May', 'June',
                   'July', 'August', 'September', 'October', 'November', 'December']

    monthly = []
    for m in range(1, 13):
        month_qs = qs.filter(month=m)
        top_cats = month_qs.values('category__name').annotate(c=Count('id')).order_by('-c')[:5]
        monthly.append({
            'month': m,
            'name': month_names[m - 1],
            'total': month_qs.count(),
            'open': month_qs.filter(status='open').count(),
            'closed': month_qs.filter(status='closed').count(),
            'top_categories': list(top_cats),
        })

    return render(request, 'reports/monthly_summary.html', {
        'monthly': monthly,
        'year': year,
        'regions': scope_regions(Region.objects.all(), request.user),
        'current_region': region_id,
        'years': range(2015, timezone.now().year + 1),
    })
