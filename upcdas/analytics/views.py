from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone
from crimes.models import CrimeCase, CrimeCategory
from core.models import Region, District, PoliceStation
import json


def _month_name(m):
    months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
              'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    return months[m - 1]


@login_required
def dashboard(request):
    current_year = timezone.now().year
    current_month = timezone.now().month
    user = request.user

    # Base queryset scoped by role
    base_qs = CrimeCase.objects.all()
    if user.is_regional:
        base_qs = base_qs.filter(region=user.region)
    elif user.is_district:
        base_qs = base_qs.filter(district=user.district)
    elif user.is_station_registrar:
        base_qs = base_qs.filter(station=user.station)

    total_cases = base_qs.count()
    this_month_cases = base_qs.filter(year=current_year, month=current_month).count()
    this_year_cases = base_qs.filter(year=current_year).count()

    # Status counts
    open_cases = base_qs.filter(status='open').count()
    closed_cases = base_qs.filter(status='closed').count()
    active_cases = base_qs.filter(status='active').count()
    court_cases = base_qs.filter(status='court').count()
    arrested = base_qs.filter(suspect_arrested=True).count()
    convicted = base_qs.filter(convicted=True).count()

    # Recovery rate
    recovery_rate = round((closed_cases / total_cases * 100), 1) if total_cases > 0 else 0

    # Monthly trend (current year)
    monthly_data = (
        base_qs.filter(year=current_year)
        .values('month')
        .annotate(count=Count('id'))
        .order_by('month')
    )
    monthly_labels = [_month_name(m) for m in range(1, 13)]
    monthly_counts = [0] * 12
    for row in monthly_data:
        monthly_counts[row['month'] - 1] = row['count']

    # Top categories
    top_categories = (
        base_qs.values('category__name')
        .annotate(count=Count('id'))
        .order_by('-count')[:10]
    )
    cat_labels = [r['category__name'] for r in top_categories]
    cat_counts = [r['count'] for r in top_categories]

    # By region
    region_data = (
        base_qs.values('region__name')
        .annotate(count=Count('id'))
        .order_by('-count')[:10]
    )
    region_labels = [r['region__name'] or 'Unknown' for r in region_data]
    region_counts = [r['count'] for r in region_data]

    # By district top 10
    district_data = (
        base_qs.values('district__name')
        .annotate(count=Count('id'))
        .order_by('-count')[:10]
    )
    dist_labels = [r['district__name'] or 'Unknown' for r in district_data]
    dist_counts = [r['count'] for r in district_data]

    # Year comparison
    prev_year = current_year - 1
    prev_monthly = (
        base_qs.filter(year=prev_year)
        .values('month').annotate(count=Count('id')).order_by('month')
    )
    prev_counts = [0] * 12
    for row in prev_monthly:
        prev_counts[row['month'] - 1] = row['count']

    # Status pie
    status_counts = {
        'Open': open_cases,
        'Under Investigation': active_cases,
        'Pending': base_qs.filter(status='pending').count(),
        'Court': court_cases,
        'Closed': closed_cases,
    }

    # Most affected region / district
    most_region = region_data[0]['region__name'] if region_data else 'N/A'
    most_district = district_data[0]['district__name'] if district_data else 'N/A'

    # Recent cases
    recent_cases = base_qs.select_related('category', 'district', 'region').order_by('-created_at')[:10]

    context = {
        'total_cases': total_cases,
        'this_month_cases': this_month_cases,
        'this_year_cases': this_year_cases,
        'open_cases': open_cases,
        'closed_cases': closed_cases,
        'active_cases': active_cases,
        'court_cases': court_cases,
        'arrested': arrested,
        'convicted': convicted,
        'recovery_rate': recovery_rate,
        'most_region': most_region,
        'most_district': most_district,
        'current_year': current_year,
        'prev_year': prev_year,
        # Chart data
        'monthly_labels': json.dumps(monthly_labels),
        'monthly_counts': json.dumps(monthly_counts),
        'prev_counts': json.dumps(prev_counts),
        'cat_labels': json.dumps(cat_labels),
        'cat_counts': json.dumps(cat_counts),
        'region_labels': json.dumps(region_labels),
        'region_counts': json.dumps(region_counts),
        'dist_labels': json.dumps(dist_labels),
        'dist_counts': json.dumps(dist_counts),
        'status_labels': json.dumps(list(status_counts.keys())),
        'status_counts': json.dumps(list(status_counts.values())),
        'recent_cases': recent_cases,
    }
    return render(request, 'analytics/dashboard.html', context)


@login_required
def regional_stats(request):
    regions = Region.objects.annotate(case_count=Count('crime_cases')).order_by('-case_count')
    current_year = timezone.now().year

    region_yearly = []
    for region in regions:
        monthly = (
            CrimeCase.objects.filter(region=region, year=current_year)
            .values('month').annotate(count=Count('id')).order_by('month')
        )
        counts = [0] * 12
        for row in monthly:
            counts[row['month'] - 1] = row['count']
        region_yearly.append({
            'region': region,
            'total': region.case_count,
            'monthly_counts': counts,
        })

    return render(request, 'analytics/regional_stats.html', {
        'region_yearly': region_yearly,
        'monthly_labels': json.dumps([_month_name(i) for i in range(1, 13)]),
        'current_year': current_year,
    })


@login_required
def district_stats(request):
    region_id = request.GET.get('region')
    districts = District.objects.annotate(case_count=Count('crime_cases')).order_by('-case_count')
    if region_id:
        districts = districts.filter(region_id=region_id)
    current_year = timezone.now().year

    return render(request, 'analytics/district_stats.html', {
        'districts': districts[:20],
        'regions': Region.objects.all(),
        'current_year': current_year,
    })


@login_required
def crime_trends(request):
    """Year-over-year crime trend analysis."""
    years = CrimeCase.objects.values_list('year', flat=True).distinct().order_by('year')
    categories = CrimeCategory.objects.filter(is_active=True)
    selected_category = request.GET.get('category')
    current_year = timezone.now().year

    qs = CrimeCase.objects.all()
    if selected_category:
        qs = qs.filter(category_id=selected_category)

    trend_data = []
    for year in years:
        year_data = {'year': year, 'total': qs.filter(year=year).count()}
        monthly = qs.filter(year=year).values('month').annotate(count=Count('id')).order_by('month')
        counts = [0] * 12
        for row in monthly:
            counts[row['month'] - 1] = row['count']
        year_data['monthly'] = counts
        trend_data.append(year_data)

    # Calculate percentage changes
    for i in range(1, len(trend_data)):
        prev = trend_data[i - 1]['total']
        curr = trend_data[i]['total']
        if prev > 0:
            trend_data[i]['change'] = round(((curr - prev) / prev) * 100, 1)
        else:
            trend_data[i]['change'] = 0

    return render(request, 'analytics/crime_trends.html', {
        'trend_data': trend_data,
        'categories': categories,
        'selected_category': selected_category,
        'monthly_labels': json.dumps([_month_name(i) for i in range(1, 13)]),
    })
