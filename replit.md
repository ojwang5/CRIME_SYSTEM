# Uganda Police Crime Data Collection and Analytics System (UPCDAS)

A centralized web-based system for Uganda Police Force that captures crime data from all police stations, categorizes crimes automatically, and generates monthly, regional, district, and national crime statistics and reports.

## Run & Operate

- **Start server:** Workflow `UPCDAS Django Server` (runs automatically)
- **Manual start:** `cd upcdas && DATABASE_URL="postgresql://postgres:password@helium/heliumdb?sslmode=disable" python manage.py runserver 0.0.0.0:8000`
- **Run migrations:** `cd upcdas && python manage.py migrate`
- **Seed data:** `cd upcdas && python manage.py seed_data --cases 400`
- **Create superuser:** `cd upcdas && python manage.py createsuperuser`

## Login Credentials

| Role | Username | Password |
|------|----------|----------|
| Super Administrator | `admin` | `Admin@2024` |
| Regional Officer | `regional_officer` | `Demo@2024` |
| District Officer | `district_officer` | `Demo@2024` |
| Station Registrar | `registrar` | `Demo@2024` |

## Stack

- **Backend:** Python 3.11 + Django 5.2
- **Database:** PostgreSQL (Replit managed)
- **Frontend:** Bootstrap 5 + Chart.js + Leaflet.js
- **Reports:** ReportLab (PDF) + OpenPyXL (Excel) + CSV
- **Auth:** Django built-in auth with custom User model + roles

## Project Structure

```
upcdas/
├── manage.py
├── upcdas/          # Settings, URLs, WSGI
├── accounts/        # Custom User model with 5 roles
├── core/            # Regions, Districts, Police Stations
├── crimes/          # Crime Categories, Offences, Crime Cases, Evidence
├── analytics/       # Dashboard, Regional/District stats, Trends
├── reports/         # PDF/Excel/CSV export + Monthly summary
├── templates/       # All HTML templates (Bootstrap 5)
├── static/          # CSS, JS, images
└── media/           # Uploaded evidence files
```

## User Roles

- **Super Administrator** — Full access: manage users, all data, system config
- **National Crime Officer** — View all regions, national dashboard
- **Regional Crime Officer** — View districts in their region only
- **District Crime Officer** — Enter/edit crimes, generate district reports
- **Station Crime Registrar** — Daily crime entry for their station

## Key Features

- National crime dashboard with Chart.js visualizations (bar, pie, line, doughnut)
- Crime heat map with Leaflet.js showing GPS-tagged incidents
- Role-based data scoping (each officer sees only relevant data)
- Crime case entry with victim, suspect, evidence upload, GPS
- Export to PDF (ReportLab), Excel (OpenPyXL), CSV
- Monthly summary reports, regional/district statistics, year-over-year trends
- 25 crime categories (Homicide, Robbery, Defilement, Cyber Crime, etc.)
- 15 Uganda police regions, 55 districts, 110+ stations (seeded)

## Architecture Decisions

- Custom `AUTH_USER_MODEL = 'accounts.User'` with role field for RBAC
- FKs from `CrimeCase` → `Region`, `District`, `Station` for fast aggregation
- `month` and `year` auto-populated on save for efficient analytics queries
- WhiteNoise for static files serving in development and production
- Crime case numbers auto-generated as `UPF-{year}-{random6char}`

## User Preferences

_Populate as you build — explicit user instructions worth remembering._

## Gotchas

- Always activate venv or ensure pythonlibs is on PATH before running management commands
- `DATABASE_URL` must be set — use the env var or pass inline
- `makemigrations` must be run after any model change before `migrate`
- Static files: run `collectstatic` before deployment
