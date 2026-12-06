"""Views for CSV / Excel bulk uploads of cases and offence catalogues."""
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from core.models import ActivityLog
from core.services import log_activity

from . import bulk_import
from .forms import BulkUploadForm, BulkUploadWithUpdateForm

logger = logging.getLogger(__name__)


UPLOAD_URL_NAMES = {
    'cases': 'case_bulk_upload',
    'categories': 'category_bulk_upload',
    'offences': 'offence_bulk_upload',
}

TEMPLATE_URL_NAMES = {
    'cases': 'case_bulk_template',
    'categories': 'category_bulk_template',
    'offences': 'offence_bulk_template',
}

IMPORT_META = {
    'cases': {
        'title': 'Bulk upload crime cases',
        'description': (
            'Add many crime cases at once from a CSV or Excel file. Each row is '
            'validated on its own, so valid rows are saved even when a few rows need fixing.'
        ),
        'template_name': 'Crime cases',
        'back_url': 'crimes:case_list',
        'back_label': 'Back to crime cases',
        'list_label': 'View imported cases',
    },
    'categories': {
        'title': 'Bulk upload offences',
        'description': (
            'Add or update the broad crime offences shown on the Offences page '
            '(for example Traffic Offence, Theft or Assault).'
        ),
        'template_name': 'Offences',
        'back_url': 'crimes:category_list',
        'back_label': 'Back to offences',
        'list_label': 'View offences',
    },
    'offences': {
        'title': 'Bulk upload categories',
        'description': (
            'Add or update the specific categories/charges shown on the Categories '
            'page (for example Speeding under Traffic Offence).'
        ),
        'template_name': 'Categories',
        'back_url': 'crimes:offence_list',
        'back_label': 'Back to categories',
        'list_label': 'View categories',
    },
}


def _require_case_importer(user):
    if not (user.is_authenticated and (user.can_enter_crime or user.can_manage)):
        raise PermissionDenied('You do not have permission to import crime cases.')


def _require_catalogue_manager(user):
    if not (user.is_authenticated and (user.is_super_admin or user.can_manage)):
        raise PermissionDenied('Only administrators can import offences and categories.')


def _run_import(kind, upload, update_existing, user):
    if kind == 'cases':
        return bulk_import.import_cases(upload, user)
    if kind == 'categories':
        return bulk_import.import_crime_categories(upload, update_existing)
    if kind == 'offences':
        return bulk_import.import_offences(upload, update_existing)
    raise ValueError(f'Unknown import kind: {kind}')


def _report_result(request, kind, result):
    noun = 'case' if kind == 'cases' else 'record'
    if result['created'] or result['updated']:
        parts = []
        if result['created']:
            parts.append(f"{result['created']} {noun}{'s' if result['created'] != 1 else ''} created")
        if result['updated']:
            parts.append(f"{result['updated']} updated")
        messages.success(request, 'Bulk import completed: ' + ', '.join(parts) + '.')
    if result['skipped']:
        messages.info(
            request,
            f"{result['skipped']} row{'s' if result['skipped'] != 1 else ''} skipped "
            'because the record already existed. Tick "Update existing records" to overwrite them.',
        )
    if result['errors']:
        messages.warning(
            request,
            f"{len(result['errors'])} row{'s' if len(result['errors']) != 1 else ''} "
            'could not be imported. See the details below.',
        )

    log_activity(
        request,
        ActivityLog.ACTION_UPLOAD,
        f"Bulk imported {kind}: {result['created']} created, "
        f"{result['updated']} updated, {result['skipped']} skipped, "
        f"{len(result['errors'])} errors.",
        module=kind,
        object_repr=f"{result['created']} created / {len(result['errors'])} errors",
    )


def _base_context(kind, request):
    meta = IMPORT_META[kind]
    return {
        'kind': kind,
        'title': meta['title'],
        'description': meta['description'],
        'template_name': meta['template_name'],
        'back_url': reverse(meta['back_url']),
        'back_label': meta['back_label'],
        'list_url': reverse(meta['back_url']),
        'list_label': meta['list_label'],
        'upload_url': reverse(f'crimes:{UPLOAD_URL_NAMES[kind]}'),
        'template_url': reverse(f'crimes:{TEMPLATE_URL_NAMES[kind]}'),
        'headers': bulk_import.template_headers(kind),
        'instructions': bulk_import.INSTRUCTIONS[kind],
        'supports_update': kind != 'cases',
        'max_rows': bulk_import.MAX_ROWS,
        'max_mb': bulk_import.MAX_UPLOAD_BYTES // (1024 * 1024),
    }


def _handle_upload(request, kind):
    form_class = BulkUploadForm if kind == 'cases' else BulkUploadWithUpdateForm
    result = None

    if request.method == 'POST':
        form = form_class(request.POST, request.FILES)
        if form.is_valid():
            update_existing = bool(form.cleaned_data.get('update_existing'))
            try:
                result = _run_import(
                    kind, form.cleaned_data['file'], update_existing, request.user
                )
            except bulk_import.ImportFileError as exc:
                messages.error(request, str(exc))
            except Exception as exc:  # pragma: no cover - defensive
                logger.exception('Bulk import failed for %s', kind)
                messages.error(request, f'The file could not be imported: {exc}')
            else:
                _report_result(request, kind, result)
        else:
            messages.error(request, 'Please choose a valid CSV or Excel file.')
    else:
        form = form_class()

    context = _base_context(kind, request)
    context['form'] = form
    context['result'] = result
    return render(request, 'crimes/bulk_upload.html', context)


@login_required
@require_http_methods(['GET', 'POST'])
def case_bulk_upload(request):
    _require_case_importer(request.user)
    return _handle_upload(request, 'cases')


@login_required
@require_http_methods(['GET', 'POST'])
def category_bulk_upload(request):
    _require_catalogue_manager(request.user)
    return _handle_upload(request, 'categories')


@login_required
@require_http_methods(['GET', 'POST'])
def offence_bulk_upload(request):
    _require_catalogue_manager(request.user)
    return _handle_upload(request, 'offences')


def _download_template(request, kind):
    fmt = (request.GET.get('format') or 'xlsx').lower()
    try:
        content, content_type, filename = bulk_import.build_template(kind, fmt)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(f'crimes:{UPLOAD_URL_NAMES[kind]}')

    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    log_activity(
        request,
        ActivityLog.ACTION_EXPORT,
        f'Downloaded {kind} bulk-upload template ({fmt}).',
        module=kind,
        object_repr=filename,
    )
    return response


@login_required
@require_http_methods(['GET'])
def case_bulk_template(request):
    _require_case_importer(request.user)
    return _download_template(request, 'cases')


@login_required
@require_http_methods(['GET'])
def category_bulk_template(request):
    _require_catalogue_manager(request.user)
    return _download_template(request, 'categories')


@login_required
@require_http_methods(['GET'])
def offence_bulk_template(request):
    _require_catalogue_manager(request.user)
    return _download_template(request, 'offences')
