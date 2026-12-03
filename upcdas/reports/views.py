"""Report generation views – PDF, Excel, CSV."""
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.db.models import Count
from django.utils import timezone
from crimes.models import CrimeCase, CrimeCategory
from core.models import Region, District, PoliceStation, ActivityLog
from core.services import log_activity
import csv
import io


def _apply_filters(request):
    qs = CrimeCase.objects.select_related('category', 'district', 'region', 'station')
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
        'regions': Region.objects.all(),
        'districts': District.objects.select_related('region').all(),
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


@login_required
def export_pdf(request):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable
    from reportlab.lib.units import cm

    qs = _apply_filters(request)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        rightMargin=1*cm, leftMargin=1*cm,
        topMargin=1.5*cm, bottomMargin=1*cm
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('Title', parent=styles['Title'],
                                  fontSize=18, textColor=colors.HexColor('#1B3A6B'),
                                  spaceAfter=6)
    subtitle_style = ParagraphStyle('Sub', parent=styles['Normal'],
                                     fontSize=10, textColor=colors.grey, spaceAfter=12)

    elements = []
    elements.append(Paragraph("Uganda Police Force", title_style))
    elements.append(Paragraph("UPCDAS – Crime Data Report", subtitle_style))
    elements.append(Paragraph(
        f"Generated: {timezone.now().strftime('%d %B %Y %H:%M')} | Total Records: {qs.count()}",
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

    doc.build(elements)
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
    qs = CrimeCase.objects.filter(year=year)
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
        'regions': Region.objects.all(),
        'current_region': region_id,
        'years': range(2015, timezone.now().year + 1),
    })
