# CDCAS — Crime Data Collection & Analytic System
## Technical Documentation

> **Version:** 1.0 &nbsp;|&nbsp; **Framework:** Django 5.2 &nbsp;|&nbsp; **Organisation:** Uganda Police Force — Criminal Investigations Directorate (CID)

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Technology Stack](#2-technology-stack)
3. [Project Structure](#3-project-structure)
4. [Installation & Setup](#4-installation--setup)
5. [Configuration & Environment](#5-configuration--environment)
6. [Data Models](#6-data-models)
7. [User Roles & Access Control](#7-user-roles--access-control)
8. [Application Modules](#8-application-modules)
   - [Accounts (`accounts`)](#81-accounts-app)
   - [Core Infrastructure (`core`)](#82-core-app)
   - [Crime Records (`crimes`)](#83-crimes-app)
   - [Analytics (`analytics`)](#84-analytics-app)
   - [Reports (`reports`)](#85-reports-app)
9. [URL Reference](#9-url-reference)
10. [Frontend Architecture](#10-frontend-architecture)
11. [Analytics & Dashboards](#11-analytics--dashboards)
12. [Reporting & Exports](#12-reporting--exports)
13. [Management Commands](#13-management-commands)
14. [Database Schema (ER Overview)](#14-database-schema-er-overview)
15. [Demo Credentials](#15-demo-credentials)
16. [Deployment Guide](#16-deployment-guide)

---

## 1. System Overview

**CDCAS** (Crime Data Collection & Analytic System) is a secure, role-based web application built for the Uganda Police Force. It enables officers at every administrative level — from station registrars to national officers — to:

- **Record** crime cases with full victim, suspect, evidence, and geolocation details
- **Analyse** crime trends through interactive charts and stat dashboards
- **Map** crime incidents geographically using Leaflet.js
- **Generate** official reports in CSV, Excel, and PDF formats
- **Manage** the police administrative hierarchy: regions, districts, and stations

The system enforces a strict **data-scoping model**: each user can only see and interact with data that falls within their assigned geographical jurisdiction (station → district → region → national → all).

---

## 2. Technology Stack

| Layer | Technology | Version |
|---|---|---|
| Web framework | Django | ≥ 5.2 |
| Database | MySQL | 8+ |
| ORM | Django ORM | — |
| Authentication | Django built-in (`AbstractUser`) | — |
| REST API | Django REST Framework | ≥ 3.17 |
| Forms | django-crispy-forms + crispy-bootstrap5 | — |
| Static files | WhiteNoise | ≥ 6.12 |
| Image handling | Pillow | ≥ 12.3 |
| Excel export | openpyxl | ≥ 3.1 |
| PDF export | ReportLab | ≥ 5.0 |
| Data import/export UI | django-import-export | ≥ 4.4 |
| Filtering | django-filter | ≥ 26.1 |
| WSGI server (prod) | Gunicorn | ≥ 26.0 |
| Frontend CSS | Bootstrap 5.3 (CDN) | — |
| Frontend icons | Bootstrap Icons 1.11 (CDN) | — |
| Charts | Chart.js 4.4 (CDN) | — |
| Maps | Leaflet.js (CDN) | — |
| PDF (client-side) | jsPDF 2.5 (CDN) | — |

---

## 3. Project Structure

```
upcdas/                          ← Django project root
├── manage.py
├── pyproject.toml               ← Dependencies (PEP 621)
├── start.sh                     ← Production start script
│
├── upcdas/                      ← Django project package
│   ├── settings.py
│   ├── urls.py                  ← Root URL conf
│   └── wsgi.py
│
├── accounts/                    ← User authentication & profiles
│   ├── models.py                ← Custom User model
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   └── forms.py
│
├── core/                        ← Geographic & police infrastructure
│   ├── models.py                ← Region, District, County, SubCounty, PoliceStation
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   └── management/
│       └── commands/
│           └── seed_data.py     ← Database seeding command
│
├── crimes/                      ← Crime case management
│   ├── models.py                ← CrimeCategory, CrimeCase, Evidence
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   └── forms.py
│
├── analytics/                   ← Dashboards and trend analysis
│   ├── views.py
│   └── urls.py
│
├── reports/                     ← CSV / Excel / PDF export
│   ├── views.py
│   └── urls.py
│
├── templates/                   ← All Django HTML templates
│   ├── base.html                ← Global layout (sidebar, topbar, scripts)
│   ├── registration/
│   │   └── login.html
│   ├── accounts/
│   │   ├── profile.html
│   │   ├── password_change.html
│   │   └── user_list.html
│   ├── core/
│   │   ├── region_list.html
│   │   ├── district_list.html
│   │   └── station_list.html
│   ├── crimes/
│   │   ├── case_list.html
│   │   ├── case_detail.html
│   │   ├── case_form.html
│   │   ├── crime_map.html
│   │   └── category_list.html
│   ├── analytics/
│   │   ├── dashboard.html
│   │   ├── crime_trends.html
│   │   ├── regional_stats.html
│   │   └── district_stats.html
│   └── reports/
│       ├── index.html
│       └── monthly_summary.html
│
└── static/
    ├── css/
    ├── js/
    └── img/
        └── cid_logo.jpg         ← UPF CID crest
```

---

## 4. Installation & Setup

### Prerequisites

- Python 3.11+
- MySQL 8+
- `pnpm` (for the Replit preview proxy — not needed for standalone deployment)

### Step-by-step

```bash
# 1. Clone the repository
git clone <repo-url>
cd upcdas

# 2. Install Python dependencies
pip install -e .
# or using pip with pyproject.toml extras:
#   pip install crispy-bootstrap5 dj-database-url django django-crispy-forms \
#   django-extensions django-filter django-import-export djangorestframework \
#   gunicorn openpyxl pillow mysqlclient python-decouple reportlab whitenoise

# 3. Set environment variables (see §5)
export DATABASE_URL="mysql://user:password@host:3306/dbname"
export SECRET_KEY="your-secret-key"
export DEBUG=False

# 4. Apply database migrations
python manage.py migrate

# 5. Collect static files
python manage.py collectstatic --noinput

# 6. Seed the database with demo data
python manage.py seed_data

# 7. Run the development server
python manage.py runserver 0.0.0.0:8000
```

---

## 5. Configuration & Environment

### Key Settings (`upcdas/settings.py`)

| Setting | Value | Purpose |
|---|---|---|
| `AUTH_USER_MODEL` | `accounts.User` | Custom user model |
| `LOGIN_URL` | `/accounts/login/` | Redirect unauthenticated users |
| `LOGIN_REDIRECT_URL` | `/analytics/dashboard/` | Post-login destination |
| `LOGOUT_REDIRECT_URL` | `/accounts/login/` | Post-logout destination |
| `CRISPY_TEMPLATE_PACK` | `bootstrap5` | Form rendering |
| `STATICFILES_STORAGE` | `whitenoise.storage.CompressedManifestStaticFilesStorage` | Compressed static serving |
| `X_FRAME_OPTIONS` | `SAMEORIGIN` | Allow iframe embed (Replit preview) |

### Environment Variables

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | ✅ | Full MySQL connection string |
| `SECRET_KEY` | ✅ | Django secret key |
| `DEBUG` | ✅ | `True` for dev, `False` for prod |
| `CSRF_TRUSTED_ORIGINS` | Prod | Comma-separated trusted domains |
| `ALLOWED_HOSTS` | Prod | Comma-separated allowed hostnames |

### Installed Apps

```python
INSTALLED_APPS = [
    # Django built-ins
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third-party
    'crispy_forms',
    'crispy_bootstrap5',
    'rest_framework',
    'django_filters',
    'import_export',
    # Local apps
    'accounts',
    'core',
    'crimes',
    'analytics',
    'reports',
]
```

### REST Framework

```python
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework.authentication.SessionAuthentication'],
    'DEFAULT_PERMISSION_CLASSES':     ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_FILTER_BACKENDS':        ['django_filters.rest_framework.DjangoFilterBackend'],
}
```

---

## 6. Data Models

### 6.1 `accounts.User`

Extends Django's `AbstractUser`. Adds role-based assignment to the police hierarchy.

| Field | Type | Description |
|---|---|---|
| `role` | CharField | One of five role values (see §7) |
| `phone` | CharField | Contact phone number |
| `badge_number` | CharField | Officer badge/service number |
| `rank` | CharField | Police rank (e.g., Inspector) |
| `region` | FK → `core.Region` | Assigned region (nullable) |
| `district` | FK → `core.District` | Assigned district (nullable) |
| `station` | FK → `core.PoliceStation` | Assigned station (nullable) |
| `profile_picture` | ImageField | Uploaded to `media/profiles/` |
| `date_joined_force` | DateField | Date of enlistment |
| `is_active` | BooleanField | Account enabled flag |

**Convenience properties:**

| Property | Returns `True` when… |
|---|---|
| `is_super_admin` | role == `super_admin` |
| `is_national` | role == `national_officer` |
| `is_regional` | role == `regional_officer` |
| `is_district` | role == `district_officer` |
| `is_station_registrar` | role == `station_registrar` |
| `can_manage` | super_admin or national_officer |
| `can_enter_crime` | district_officer, station_registrar, or super_admin |

---

### 6.2 `core.Region`

Top-level administrative division (e.g., Kampala Metropolitan, Northern).

| Field | Type | Description |
|---|---|---|
| `name` | CharField (unique) | Region name |
| `code` | CharField (unique) | Short code (e.g., `KLA`) |
| `headquarters` | CharField | HQ city/town |
| `created_at` | DateTimeField | Auto-set on creation |

**Methods:** `total_cases()` → integer count of all cases in region.

---

### 6.3 `core.District`

| Field | Type | Description |
|---|---|---|
| `name` | CharField | District name |
| `region` | FK → Region | Parent region |
| `code` | CharField | Short code |
| `population` | PositiveIntegerField | Census population |
| `area_sqkm` | FloatField | Area in square kilometres |
| `created_at` | DateTimeField | Auto-set |

**Constraint:** `unique_together = ['name', 'region']`  
**Methods:** `total_cases()` → integer count.

---

### 6.4 `core.County` and `core.SubCounty`

Sub-district divisions used for fine-grained location tagging.

| Model | Parent FK | Key Field |
|---|---|---|
| `County` | `District` | `name` |
| `SubCounty` | `County` | `name` |

---

### 6.5 `core.PoliceStation`

| Field | Type | Description |
|---|---|---|
| `name` | CharField | Station name |
| `code` | CharField (unique) | Station code |
| `station_type` | CharField | `divisional`, `central`, `sub`, `post`, `outpost` |
| `district` | FK → District | Parent district |
| `region` | FK → Region | Parent region |
| `latitude` | FloatField | GPS latitude |
| `longitude` | FloatField | GPS longitude |
| `officer_in_charge` | CharField | OC name |
| `phone` | CharField | Station phone |
| `email` | EmailField | Station email |

---

### 6.6 `crimes.CrimeCategory`

| Field | Type | Description |
|---|---|---|
| `name` | CharField (unique) | APP 111 section name (e.g., Homicides) |
| `code` | CharField | Short code (e.g., `APP01`) |
| `severity` | CharField | `low`, `medium`, `high`, `critical` |
| `order` | PositiveSmallIntegerField | Display order of the APP 111 section |
| `description` | TextField | Narrative description |

The catalogue follows the Uganda Police **APP 111: Crime by Crime** return: 13 sections (Homicides, Economic Crimes, Sex-related Offences, Child-related Offences, Breakings, Thefts, Robberies, Assaults, Other Crimes in General, Terrorism, Political/Media Offences, Narcotics/Drugs and Other Laws) containing 101 specific crimes. Each specific crime is an `Offence` row carrying its APP 111 serial `number` and the law usually cited.

---

### 6.7 `crimes.CrimeCase`

The central record of the system.

| Field | Type | Description |
|---|---|---|
| `case_number` | CharField (unique) | Auto-generated reference (e.g., `CAS-2024-00001`) |
| `station` | FK → PoliceStation | Recording station |
| `district` | FK → District | Incident district |
| `region` | FK → Region | Incident region |
| `category` | FK → CrimeCategory | Crime type |
| `offence` | CharField | Specific offence description |
| `date_reported` | DateField | Date case was reported |
| `date_occurred` | DateField | Date crime occurred (nullable) |
| `victim_details` | TextField | Victim information |
| `suspect_details` | TextField | Suspect information |
| `status` | CharField | `open`, `active`, `court`, `closed` |
| `latitude` | FloatField | GPS latitude of incident |
| `longitude` | FloatField | GPS longitude of incident |
| `property_lost` | DecimalField | Estimated value of property lost |
| `convicted` | BooleanField | Whether suspect was convicted |
| `notes` | TextField | Investigator notes |
| `created_by` | FK → User | Officer who created the record |
| `created_at` | DateTimeField | Auto-set |
| `updated_at` | DateTimeField | Auto-updated |

**Status choices:**

| Value | Label |
|---|---|
| `open` | Open |
| `active` | Under Investigation |
| `court` | Before Court |
| `closed` | Closed |

---

### 6.8 `crimes.Evidence`

Files attached to a crime case.

| Field | Type | Description |
|---|---|---|
| `case` | FK → CrimeCase | Parent case |
| `title` | CharField | Evidence item title |
| `evidence_type` | CharField | `document`, `image`, `video`, `other` |
| `file` | FileField | Uploaded to `media/evidence/` |
| `description` | TextField | Notes on the evidence |
| `uploaded_at` | DateTimeField | Auto-set |

---

## 7. User Roles & Access Control

CDCAS enforces hierarchical, geography-scoped access. A user can only view and create records within their assigned jurisdiction.

| Role | Code | Scope | Capabilities |
|---|---|---|---|
| **Super Administrator** | `super_admin` | All data nationwide | Full CRUD on all records; user management; admin panel access |
| **National Crime Officer** | `national_officer` | All data nationwide | View all data; generate national reports; manage users |
| **Regional Crime Officer** | `regional_officer` | Assigned region only | View/analyse cases within region; regional reports |
| **District Crime Officer** | `district_officer` | Assigned district only | Create and manage cases; district reports |
| **Station Crime Registrar** | `station_registrar` | Assigned station only | Create and manage cases at their station |

### Data Scoping Implementation

All analytics views use a `_scoped_qs(user)` helper that applies the correct queryset filter:

```python
def _scoped_qs(user):
    qs = CrimeCase.objects.all()
    if user.is_super_admin or user.is_national:
        return qs
    elif user.is_regional:
        return qs.filter(region=user.region)
    elif user.is_district:
        return qs.filter(district=user.district)
    else:  # station_registrar
        return qs.filter(station=user.station)
```

All views are protected by `@login_required`. No public or anonymous access to any system page.

---

## 8. Application Modules

### 8.1 Accounts App

**Purpose:** Authentication, user management, profiles, and password management.

#### Views

| View | URL Name | Method | Description |
|---|---|---|---|
| `login_view` | `accounts:login` | GET/POST | Custom login form with demo account shortcuts |
| `logout_view` | `accounts:logout` | GET | Logs out and redirects to login |
| `UserListView` | `accounts:user_list` | GET | Paginated list of all users (super_admin / national only) |
| `profile_view` | `accounts:profile` | GET | Displays the logged-in user's profile card |
| `password_change_view` | `accounts:password_change` | GET/POST | Password change using Django's `PasswordChangeForm`; calls `update_session_auth_hash` to keep session alive |

#### Forms

- `LoginForm` — username and password with Bootstrap styling
- `UserCreationForm` / `UserChangeForm` — standard Django forms, styled with crispy-forms

---

### 8.2 Core App

**Purpose:** Manage the police administrative geography: regions, districts, counties, sub-counties, and stations.

#### Views

| View | URL Name | Description |
|---|---|---|
| `RegionListView` | `core:region_list` | Lists all Uganda police regions |
| `DistrictListView` | `core:district_list` | Lists all districts with region grouping |
| `StationListView` | `core:station_list` | Lists all stations with type and location |

All list views are read-only for most roles. Create/update/delete is available via the Django admin panel for super_admin accounts.

---

### 8.3 Crimes App

**Purpose:** Core case management — creating, viewing, searching, and mapping crime cases.

#### Views

| View | URL Name | Method | Description |
|---|---|---|---|
| `CrimeCaseListView` | `crimes:case_list` | GET | Filterable, paginated list of cases; scoped by user role |
| `CrimeCaseDetailView` | `crimes:case_detail` | GET | Full case detail with evidence list |
| `CrimeCaseCreateView` | `crimes:case_create` | GET/POST | New case form; pre-fills station/district/region from user profile |
| `CrimeCaseUpdateView` | `crimes:case_update` | GET/POST | Edit an existing case |
| `CrimeCaseDeleteView` | `crimes:case_delete` | POST | Delete case (super_admin only) |
| `crime_map` | `crimes:crime_map` | GET | Interactive Leaflet map of all scoped cases with category markers |
| `CategoryListView` | `crimes:category_list` | GET | Lists all crime categories with severity badges |

#### Case Filtering

The case list supports filtering by:
- Date range (`date_from`, `date_to`)
- Region, District, Station
- Crime category
- Status (`open`, `active`, `court`, `closed`)
- Free-text search (case number, offence, victim/suspect names)

---

### 8.4 Analytics App

**Purpose:** Aggregated dashboards and trend charts. All data is scoped to the user's jurisdiction.

#### Views

| View | URL Name | Description |
|---|---|---|
| `dashboard` | `analytics:dashboard` | Main KPI dashboard with 8 stat cards and 5 interactive charts |
| `crime_trends` | `analytics:crime_trends` | Month-by-month trend line chart over 12 months |
| `regional_stats` | `analytics:regional_stats` | Bar chart + table of cases by region, with year-on-year breakdown |
| `district_stats` | `analytics:district_stats` | Cases by district with bar chart and summary table |

#### Dashboard Stat Cards

1. Total Cases
2. Open Cases
3. Cases Under Investigation
4. Cases Before Court
5. Closed/Resolved Cases
6. Conviction Rate (%)
7. Total Property Lost (UGX)
8. Cases This Month

#### Dashboard Charts (Chart.js)

| Chart ID | Type | Data |
|---|---|---|
| `categoryChart` | Doughnut | Cases by crime category (top 10) |
| `trendChart` | Line | Monthly case count over last 12 months |
| `statusChart` | Bar | Cases grouped by status |
| `regionChart` | Horizontal bar | Cases by region |
| `severityChart` | Pie | Cases by crime severity level |

All charts expose **CSV export** and **PDF export** buttons that call helper functions (`exportChartCSV`, `exportChartPDF`) defined in `base.html`.

---

### 8.5 Reports App

**Purpose:** Generate downloadable reports in multiple formats.

#### Views

| View | URL Name | Method | Output |
|---|---|---|---|
| `reports_index` | `reports:index` | GET | Report generation landing page with format options |
| `export_csv` | `reports:export_csv` | GET | Filtered case data as `.csv` |
| `export_excel` | `reports:export_excel` | GET | Formatted `.xlsx` workbook via openpyxl |
| `export_pdf` | `reports:export_pdf` | GET | Formatted `.pdf` with UPF branding via ReportLab |
| `monthly_summary` | `reports:monthly_summary` | GET | Monthly case summary table with print/export options |

Report output is always scoped to the requesting user's jurisdiction, ensuring officers cannot download data outside their access level.

---

## 9. URL Reference

### Root (`upcdas/urls.py`)

| Path | Resolves To |
|---|---|
| `/` | Redirects → `/analytics/dashboard/` |
| `/accounts/` | `accounts.urls` |
| `/core/` | `core.urls` |
| `/crimes/` | `crimes.urls` |
| `/analytics/` | `analytics.urls` |
| `/reports/` | `reports.urls` |
| `/admin/` | Django admin panel |

### Accounts (`/accounts/`)

| Path | Name | Description |
|---|---|---|
| `login/` | `accounts:login` | Login page |
| `logout/` | `accounts:logout` | Logout |
| `users/` | `accounts:user_list` | User list |
| `profile/` | `accounts:profile` | My profile |
| `password-change/` | `accounts:password_change` | Change password |

### Core (`/core/`)

| Path | Name | Description |
|---|---|---|
| `regions/` | `core:region_list` | Region list |
| `districts/` | `core:district_list` | District list |
| `stations/` | `core:station_list` | Station list |

### Crimes (`/crimes/`)

| Path | Name | Description |
|---|---|---|
| `cases/` | `crimes:case_list` | Case list |
| `cases/new/` | `crimes:case_create` | New case form |
| `cases/<pk>/` | `crimes:case_detail` | Case detail |
| `cases/<pk>/edit/` | `crimes:case_update` | Edit case |
| `cases/<pk>/delete/` | `crimes:case_delete` | Delete case |
| `map/` | `crimes:crime_map` | Crime map |
| `categories/` | `crimes:category_list` | Category list |

### Analytics (`/analytics/`)

| Path | Name | Description |
|---|---|---|
| `dashboard/` | `analytics:dashboard` | Main dashboard |
| `trends/` | `analytics:crime_trends` | Crime trends |
| `regional/` | `analytics:regional_stats` | Regional breakdown |
| `district/` | `analytics:district_stats` | District breakdown |

### Reports (`/reports/`)

| Path | Name | Description |
|---|---|---|
| `` (index) | `reports:index` | Report hub |
| `csv/` | `reports:export_csv` | Download CSV |
| `excel/` | `reports:export_excel` | Download Excel |
| `pdf/` | `reports:export_pdf` | Download PDF |
| `monthly/` | `reports:monthly_summary` | Monthly summary page |

---

## 10. Frontend Architecture

### Layout System

All authenticated pages inherit from `base.html`, which provides:

```
┌─────────────────────────────────────────────┐
│  TOPBAR (fixed, full viewport width)         │
│  [UPF Crest] Uganda Police Force    [User ▾] │
└─────────────────────────────────────────────┘
┌──────────┬──────────────────────────────────┐
│ SIDEBAR  │ MAIN CONTENT AREA                │
│ (fixed)  │ (margin-left = sidebar width)    │
│ [≡ btn]  │                                  │
│ Nav links│  {% block content %}             │
│          │                                  │
│ [User]   │                                  │
└──────────┴──────────────────────────────────┘
```

### Topbar

- `position: fixed; top: 0; left: 0; right: 0; z-index: 1001` — spans full viewport width
- Left: CID crest image + "Uganda Police Force" + system name + motto
- Right: notification bell + user dropdown (profile / change password / manage users) + "Sign out" button
- Bottom border: 3px solid UPF gold (`#D4A017`)

### Sidebar

- `position: fixed; left: 0; top: 0; z-index: 1000; padding-top: 60px` — content begins below topbar
- Width: `255px` (open), `66px` (collapsed icon-only mode)
- Collapse toggle button: chevron button in the sidebar, below the topbar level
- Collapse state persisted in `localStorage('upcdas_sb')`
- Bottom strip: username + role label + Sign Out link

### Sidebar Navigation Sections

1. **Overview** — Dashboard, Crime Trends, Regional Stats, District Stats
2. **Crime Records** — Crime Cases, New Case, Crime Map, Categories
3. **Administration** — Regions, Districts, Police Stations, Users (admin only)
4. **Reports** — Generate Reports, Monthly Summary
5. **System** — Admin Panel (super_admin only)

### Colour Palette

| Token | Hex | Usage |
|---|---|---|
| `--upf-navy` | `#1B3A6B` | Topbar, sidebar, primary buttons |
| `--upf-dark` | `#0d2444` | Hover states |
| `--upf-gold` | `#D4A017` | Accents, active nav items, borders |
| `--upf-red` | `#C0392B` | Danger states |
| `--upf-light` | `#EEF2FF` | Page backgrounds |

### CDN Dependencies

All frontend libraries are loaded from CDN — no local build step required:

```html
<!-- CSS -->
bootstrap@5.3.3
bootstrap-icons@1.11.3

<!-- JS -->
bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js
chart.js@4.4.3/dist/chart.umd.min.js
jspdf@2.5.1/jspdf.umd.min.js
leaflet (latest, for crime map)
```

---

## 11. Analytics & Dashboards

### Dashboard Context Variables

The `dashboard` view passes the following to `analytics/dashboard.html`:

| Variable | Type | Description |
|---|---|---|
| `total_cases` | int | Total scoped cases |
| `open_cases` | int | Cases with status `open` |
| `active_cases` | int | Cases under investigation |
| `court_cases` | int | Cases before court |
| `closed_cases` | int | Closed/resolved cases |
| `conviction_rate` | float | `convicted / closed_cases × 100` |
| `property_lost` | Decimal | Total value of property lost |
| `cases_this_month` | int | Cases reported in current month |
| `category_data` | QuerySet | Cases grouped by category |
| `monthly_data` | list | 12-month rolling case counts |
| `status_data` | QuerySet | Cases grouped by status |
| `region_data` | QuerySet | Cases grouped by region |
| `severity_data` | QuerySet | Cases grouped by severity |
| `recent_cases` | QuerySet | 10 most recent cases |

### Chart Export

Charts support two export modes via buttons rendered next to each chart:

- **CSV export** — downloads a `.csv` of the chart's labels and dataset values
- **PDF export** — renders the chart canvas as a base64 PNG into a jsPDF A4 landscape document with a UPF-branded header

Chart instances are stored in `window.chartInstances[chartId]` at creation time for access by the export helpers.

---

## 12. Reporting & Exports

### CSV Export

- Endpoint: `/reports/csv/`
- Accepts query parameters for filtering (same as case list)
- Returns `Content-Disposition: attachment; filename="upcdas_cases_<date>.csv"`
- Columns: Case Number, Date, Region, District, Station, Category, Offence, Status, Convicted, Property Lost

### Excel Export

- Endpoint: `/reports/excel/`
- Built with **openpyxl**
- Features: header row with UPF navy fill, auto-width columns, freeze top row
- Returns `.xlsx` attachment

### PDF Export

- Endpoint: `/reports/pdf/`
- Built with **ReportLab**
- Features: UPF-branded cover header (navy bar, gold accent, crest), tabular case data, page numbers, generation timestamp
- Returns `.pdf` attachment

### Monthly Summary

- Endpoint: `/reports/monthly/`
- HTML page showing a month-by-month table of case counts, categorised by crime type
- Supports browser print (`window.print()`) and in-page CSV download

---

## 13. Management Commands

### `seed_data`

```bash
python manage.py seed_data
```

Populates the database with clearly marked synthetic Ugandan demonstration data:

| Category | Records Created |
|---|---|
| Regions | 15 Uganda Police Force regions |
| Districts | All 146 districts and city authorities from the bundled boundary catalogue |
| Police Stations | 699 district, divisional, and police-post records with Uganda coordinates |
| Crime Catalogue | 13 APP 111 sections and 101 specific crimes |
| Users | 1 superuser (`admin`) + 3 role-demo users |
| Crime Cases | 20,000 synthetic cases by default, distributed across all districts and divisions over five years |

Case numbers start with `DEMO-` and narratives are marked as synthetic. On an existing database the command also migrates cases from the old ad-hoc catalogue into the matching APP 111 section/specific crime before removing the old entries. It then appends cases on each run; use `--cases`, `--years`, `--end-date`, and `--seed` to control the generated dataset. The case count must be at least the number of districts to guarantee nationwide coverage. `--flush` clears existing crime and geographic reference data before reseeding; use it only when intentionally replacing a demo database.

After seeding, train and refresh the intelligence models with:

```bash
python manage.py train_intelligence
```

### Django Admin

The standard Django admin panel is available at `/admin/` for super_admin accounts. All models are registered and support django-import-export for bulk data import/export via CSV/Excel.

---

## 14. Database Schema (ER Overview)

```
accounts_user
  ├── FK → core_region
  ├── FK → core_district
  └── FK → core_policestation

core_region
  └── HAS MANY → core_district
                   └── HAS MANY → core_policestation
                   └── HAS MANY → core_county
                                   └── HAS MANY → core_subcounty

crimes_crimecase
  ├── FK → core_policestation
  ├── FK → core_district
  ├── FK → core_region
  ├── FK → crimes_crimecategory
  ├── FK → accounts_user (created_by)
  └── HAS MANY → crimes_evidence

crimes_evidence
  └── FK → crimes_crimecase
```

### Entity Cardinality Summary

| Relationship | Cardinality |
|---|---|
| Region → Districts | 1 : N |
| District → Counties | 1 : N |
| County → SubCounties | 1 : N |
| District → PoliceStations | 1 : N |
| Region → PoliceStations | 1 : N |
| CrimeCategory → CrimeCases | 1 : N |
| PoliceStation → CrimeCases | 1 : N |
| CrimeCase → Evidence | 1 : N |
| User → CrimeCases (author) | 1 : N |
| Region/District/Station → Users | 1 : N |

---

## 15. Demo Credentials

> ⚠️ These accounts are created by `python manage.py seed_data` for demonstration only. Change all passwords before production use.

| Role | Username | Password | Data Scope |
|---|---|---|---|
| Super Administrator | `admin` | `Admin@2024` | All data nationwide |
| Regional Crime Officer | `regional_officer` | `Demo@2024` | Kampala Metropolitan region |
| District Crime Officer | `district_officer` | `Demo@2024` | Kampala district |
| Station Crime Registrar | `registrar` | `Demo@2024` | Central Police Station |

The login page includes a collapsible **"Demo accounts"** table with one-click fill buttons for each account.

---

## 16. Deployment Guide

### Production Checklist

```python
# settings.py
DEBUG = False
ALLOWED_HOSTS = ['your-domain.com']
CSRF_TRUSTED_ORIGINS = ['https://your-domain.com']
SECRET_KEY = os.environ['SECRET_KEY']  # Use env var, never hardcode
```

### Starting the Production Server (Gunicorn)

```bash
# Collect static files
python manage.py collectstatic --noinput

# Run with Gunicorn
gunicorn upcdas.wsgi:application \
  --bind 0.0.0.0:8000 \
  --workers 4 \
  --timeout 120
```

Or use the included `start.sh`:

```bash
chmod +x start.sh
./start.sh
```

### Static Files

WhiteNoise serves static files directly from Gunicorn without a separate web server. The `CompressedManifestStaticFilesStorage` backend compresses and fingerprints assets automatically on `collectstatic`.

### Media Files

Evidence file uploads are stored in `MEDIA_ROOT` (`media/`). In production, this directory should be on persistent storage (e.g., a mounted volume or S3-compatible object store via a custom storage backend).

### Database Migrations

```bash
# Check pending migrations
python manage.py showmigrations

# Apply all migrations
python manage.py migrate

# After a code deployment with model changes:
python manage.py migrate --run-syncdb
```

### YoolaSMS Alert Delivery

Set `YOOLASMS_API_KEY`, `YOOLASMS_CALLBACK_SECRET`, `YOOLASMS_SENDER`, and
`YOOLASMS_SANDBOX` in the deployment environment (see `upcdas/.env.example`).
Keep sandbox enabled while checking the integration; set it to `False` only
when authorized to send chargeable messages. The alert queue's **Send SMS**
action is manual and available to national officers and super administrators.

Create active `AlertRecipient` records in Django Admin with the correct role,
district/region, and recipient phone number. Recipients are matched to the
alert's scope. SMS attempts and provider outcomes are recorded in the alert
queue; already accepted messages are not sent again to the same number.

In the YoolaSMS API Key settings, register this HTTPS callback URL:
`https://<your-domain>/intelligence/sms/yoolasms/callback/`. Set
`YOOLASMS_CALLBACK_SECRET` to the callback secret shown by YoolaSMS. The
callback updates delivery status only after verifying the provider's
`X-YoolaSMS-Signature` HMAC. The callback must be reachable over public HTTPS.

### Security Hardening (Recommended)

- Set `SECURE_SSL_REDIRECT = True` when behind HTTPS
- Set `SESSION_COOKIE_SECURE = True` and `CSRF_COOKIE_SECURE = True`
- Set `SECURE_HSTS_SECONDS = 31536000`
- Use environment variables for all secrets (never commit `.env` or `settings.py` with secrets)
- Rotate demo account passwords immediately after first deployment
- Restrict `/admin/` access by IP using a reverse proxy if possible

---

*Documentation generated: July 2026 — CDCAS v1.0*  
*Uganda Police Force — Criminal Investigations Directorate*
