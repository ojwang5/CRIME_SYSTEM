from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Count, Q
from django.utils import timezone
from crimes.models import CrimeCase, CrimeCategory
from core.models import Region, District, PoliceStation
import json


def _month_name(m):
    return ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][m - 1]


def _scoped_qs(user):
    """Return a CrimeCase queryset scoped to the user's role."""
    qs = CrimeCase.objects.all()
    if user.is_regional:
        qs = qs.filter(region=user.region)
    elif user.is_district:
        qs = qs.filter(district=user.district)
    elif user.is_station_registrar:
        qs = qs.filter(station=user.station)
    return qs


@login_required
def dashboard(request):
    current_year = timezone.now().year
    current_month = timezone.now().month
    user = request.user
    base_qs = _scoped_qs(user)

    total_cases      = base_qs.count()
    this_month_cases = base_qs.filter(year=current_year, month=current_month).count()
    this_year_cases  = base_qs.filter(year=current_year).count()

    open_cases   = base_qs.filter(status='open').count()
    closed_cases = base_qs.filter(status='closed').count()
    active_cases = base_qs.filter(status='active').count()
    court_cases  = base_qs.filter(status='court').count()
    arrested     = base_qs.filter(suspect_arrested=True).count()
    convicted    = base_qs.filter(convicted=True).count()

    recovery_rate = round((closed_cases / total_cases * 100), 1) if total_cases > 0 else 0

    # Monthly trend (current year)
    monthly_labels = [_month_name(m) for m in range(1, 13)]
    monthly_counts = [0] * 12
    for row in base_qs.filter(year=current_year).values('month').annotate(count=Count('id')).order_by('month'):
        monthly_counts[row['month'] - 1] = row['count']

    # Previous year comparison
    prev_year = current_year - 1
    prev_counts = [0] * 12
    for row in base_qs.filter(year=prev_year).values('month').annotate(count=Count('id')).order_by('month'):
        prev_counts[row['month'] - 1] = row['count']

    # Top categories
    top_categories = base_qs.values('category__name').annotate(count=Count('id')).order_by('-count')[:10]
    cat_labels = [r['category__name'] for r in top_categories]
    cat_counts = [r['count'] for r in top_categories]

    # By region
    region_data   = base_qs.values('region__name').annotate(count=Count('id')).order_by('-count')[:10]
    region_labels = [r['region__name'] or 'Unknown' for r in region_data]
    region_counts = [r['count'] for r in region_data]

    # By district
    district_data = base_qs.values('district__name').annotate(count=Count('id')).order_by('-count')[:10]
    dist_labels   = [r['district__name'] or 'Unknown' for r in district_data]
    dist_counts   = [r['count'] for r in district_data]

    # Status breakdown
    status_counts = {
        'Open': open_cases,
        'Under Investigation': active_cases,
        'Pending': base_qs.filter(status='pending').count(),
        'Court': court_cases,
        'Closed': closed_cases,
    }

    most_region   = region_data[0]['region__name']   if region_data   else 'N/A'
    most_district = district_data[0]['district__name'] if district_data else 'N/A'
    recent_cases  = base_qs.select_related(
        'category', 'offence', 'district', 'region',
    ).order_by('-created_at')[:10]

    return render(request, 'analytics/dashboard.html', {
        'total_cases': total_cases, 'this_month_cases': this_month_cases,
        'this_year_cases': this_year_cases, 'open_cases': open_cases,
        'closed_cases': closed_cases, 'active_cases': active_cases,
        'court_cases': court_cases, 'arrested': arrested,
        'convicted': convicted, 'recovery_rate': recovery_rate,
        'most_region': most_region, 'most_district': most_district,
        'current_year': current_year, 'prev_year': prev_year,
        'monthly_labels': json.dumps(monthly_labels),
        'monthly_counts': json.dumps(monthly_counts),
        'prev_counts':    json.dumps(prev_counts),
        'cat_labels':     json.dumps(cat_labels),
        'cat_counts':     json.dumps(cat_counts),
        'region_labels':  json.dumps(region_labels),
        'region_counts':  json.dumps(region_counts),
        'dist_labels':    json.dumps(dist_labels),
        'dist_counts':    json.dumps(dist_counts),
        'status_labels':  json.dumps(list(status_counts.keys())),
        'status_counts':  json.dumps(list(status_counts.values())),
        'recent_cases': recent_cases,
    })


@login_required
def regional_stats(request):
    user = request.user

    # District officers and station registrars have no access to regional stats
    if user.is_district or user.is_station_registrar:
        messages.error(request, "You do not have permission to view regional statistics.")
        return redirect('analytics:dashboard')

    current_year = timezone.now().year

    # Scope regions based on role
    if user.is_regional:
        if not user.region:
            regions_qs = Region.objects.none()
        else:
            regions_qs = Region.objects.filter(pk=user.region_id)
    elif user.is_district:
        if not user.district:
            regions_qs = Region.objects.none()
        else:
            regions_qs = Region.objects.filter(pk=user.district.region_id)
    elif user.is_station_registrar:
        if not user.station:
            regions_qs = Region.objects.none()
        else:
            regions_qs = Region.objects.filter(pk=user.station.region_id)
    else:
        regions_qs = Region.objects.all()

    base_qs = _scoped_qs(user)
    region_yearly = []
    for region in regions_qs:
        case_total = base_qs.filter(region=region).count()
        monthly = (
            base_qs.filter(region=region, year=current_year)
            .values('month').annotate(count=Count('id')).order_by('month')
        )
        counts = [0] * 12
        for row in monthly:
            counts[row['month'] - 1] = row['count']
        region_yearly.append({
            'region': region,
            'total': case_total,
            'monthly_counts': counts,
        })

    # Sort by total descending
    region_yearly.sort(key=lambda x: x['total'], reverse=True)

    return render(request, 'analytics/regional_stats.html', {
        'region_yearly': region_yearly,
        'monthly_labels': json.dumps([_month_name(i) for i in range(1, 13)]),
        'current_year': current_year,
    })


@login_required
def district_stats(request):
    user = request.user
    region_id = request.GET.get('region')
    category_id = request.GET.get('category')
    current_year = timezone.now().year

    base_qs = _scoped_qs(user)

    selected_category = None
    if category_id:
        try:
            selected_category = CrimeCategory.objects.filter(pk=int(category_id)).first()
        except (TypeError, ValueError):
            selected_category = None
        if selected_category is not None:
            base_qs = base_qs.filter(category=selected_category)
        else:
            category_id = ''

    # Scope districts based on role
    if user.is_regional:
        districts = District.objects.filter(region=user.region)
    elif user.is_district:
        districts = District.objects.filter(pk=user.district_id)
    elif user.is_station_registrar:
        districts = District.objects.filter(pk=user.station.district_id) if user.station else District.objects.none()
    else:
        districts = District.objects.all()
        if region_id:
            districts = districts.filter(region_id=region_id)

    # Annotate with case counts from scoped queryset
    district_ids = list(districts.values_list('id', flat=True))
    case_counts_map = dict(
        base_qs.filter(district_id__in=district_ids)
        .values('district_id')
        .annotate(count=Count('id'))
        .values_list('district_id', 'count')
    )
    district_list = []
    for d in districts.select_related('region')[:20]:
        district_list.append({
            'district': d,
            'case_count': case_counts_map.get(d.id, 0),
        })
    district_list.sort(key=lambda x: x['case_count'], reverse=True)

    return render(request, 'analytics/district_stats.html', {
        'district_list': district_list,
        'regions': Region.objects.all() if (user.is_super_admin or user.is_national) else Region.objects.none(),
        'categories': CrimeCategory.objects.filter(is_active=True).order_by('name'),
        'selected_region': region_id or '',
        'selected_category': category_id or '',
        'selected_category_name': selected_category.name if selected_category else '',
        'current_year': current_year,
    })


@login_required
def crime_trends(request):
    user = request.user
    base_qs = _scoped_qs(user)

    categories = CrimeCategory.objects.filter(is_active=True)
    selected_category = request.GET.get('category')
    region_id = request.GET.get('region', '')
    district_id = request.GET.get('district', '')

    qs = base_qs
    if selected_category:
        qs = qs.filter(category_id=selected_category)

    show_region_filter = False
    show_district_filter = False
    # Region/District filtering with role constraints
    if user.is_regional:
        regions = Region.objects.filter(pk=user.region_id) if user.region_id else Region.objects.none()
        show_region_filter = True
        if region_id and str(user.region_id) != str(region_id):
            region_id = str(user.region_id)
        if not region_id and user.region_id:
            region_id = str(user.region_id)
        if region_id:
            qs = qs.filter(region_id=region_id)
        districts = District.objects.filter(region_id=region_id).select_related('region') if region_id else District.objects.none()
        show_district_filter = bool(region_id and districts.exists())
        if district_id:
            qs = qs.filter(district_id=district_id)
    elif user.is_district:
        regions = Region.objects.none()
        districts = District.objects.filter(pk=user.district_id) if user.district_id else District.objects.none()
        show_region_filter = False
        show_district_filter = False
        if district_id and str(user.district_id) != str(district_id):
            district_id = str(user.district_id)
        if not district_id and user.district_id:
            district_id = str(user.district_id)
        if district_id:
            qs = qs.filter(district_id=district_id)
    elif user.is_station_registrar:
        regions = Region.objects.none()
        districts = District.objects.filter(pk=user.station.district_id) if user.station_id else District.objects.none()
        show_region_filter = False
        show_district_filter = False
        if district_id and str(user.station.district_id) != str(district_id):
            district_id = str(user.station.district_id)
        if not district_id and user.station_id:
            district_id = str(user.station.district_id)
        if district_id:
            qs = qs.filter(district_id=district_id)
    else:
        # super_admin / national
        regions = Region.objects.all()
        show_region_filter = True
        if region_id:
            qs = qs.filter(region_id=region_id)
            districts = District.objects.filter(region_id=region_id).select_related('region')
            show_district_filter = True
        else:
            districts = District.objects.none()
            show_district_filter = False
        if district_id:
            qs = qs.filter(district_id=district_id)

    years = qs.values_list('year', flat=True).distinct().order_by('year')

    trend_data = []
    for year in years:
        year_qs = qs.filter(year=year)
        year_data = {'year': year, 'total': year_qs.count()}
        monthly = year_qs.values('month').annotate(count=Count('id')).order_by('month')
        counts = [0] * 12
        for row in monthly:
            counts[row['month'] - 1] = row['count']
        year_data['monthly'] = counts
        trend_data.append(year_data)

    for i in range(1, len(trend_data)):
        prev = trend_data[i - 1]['total']
        curr = trend_data[i]['total']
        trend_data[i]['change'] = round(((curr - prev) / prev) * 100, 1) if prev > 0 else 0

    sort_key = request.GET.get('sort', 'year_asc')
    if sort_key == 'year_desc':
        trend_data.sort(key=lambda x: x['year'], reverse=True)
    elif sort_key == 'total_desc':
        trend_data.sort(key=lambda x: x['total'], reverse=True)
    elif sort_key == 'total_asc':
        trend_data.sort(key=lambda x: x['total'])
    else:
        trend_data.sort(key=lambda x: x['year'])

    return render(request, 'analytics/crime_trends.html', {
        'trend_data': trend_data,
        'categories': categories,
        'regions': regions,
        'districts': districts,
        'show_region_filter': show_region_filter,
        'show_district_filter': show_district_filter,
        'selected_category': selected_category,
        'selected_region': region_id,
        'selected_district': district_id,
        'selected_sort': sort_key,
        'monthly_labels': json.dumps([_month_name(i) for i in range(1, 13)]),
    })
