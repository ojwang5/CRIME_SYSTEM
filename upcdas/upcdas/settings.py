"""
Django settings for Uganda Police Crime Data Collection and Analytics System (UPCDAS).
"""
import os
from pathlib import Path
from decouple import config, Csv

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config('SECRET_KEY', default='django-insecure-upcdas-change-in-production-2024')
DEBUG = config('DEBUG', default=True, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='*', cast=Csv())

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third-party
    'crispy_forms',
    'crispy_bootstrap5',
    'django_filters',
    'rest_framework',
    'import_export',
    # Local
    'accounts',
    'core',
    'crimes',
    'analytics',
    'reports',
    'ai_engine',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'upcdas.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'upcdas.wsgi.application'

# Database
import os
DATABASE_URL = config('DATABASE_URL', default='')
if DATABASE_URL:
    import dj_database_url
    DATABASES = {'default': dj_database_url.parse(DATABASE_URL)}
else:
    # Local development fallback: avoid crashing when MySQL/XAMPP is not running.
    # Set MYSQL_DATABASE/MYSQL_* (or DATABASE_URL) to use MySQL.
    sqlite_fallback = BASE_DIR / 'db.sqlite3'
    use_sqlite_fallback = config('USE_SQLITE_FALLBACK', default='true', cast=bool)
    if use_sqlite_fallback:
        DATABASES = {
            'default': {
                'ENGINE': 'django.db.backends.sqlite3',
                'NAME': sqlite_fallback,
            }
        }
    else:
        DATABASES = {
            'default': {
                'ENGINE': 'upcdas.mysql_compat',
                'NAME': config('MYSQL_DATABASE', default='upcdas_db'),
                'USER': config('MYSQL_USER', default='root'),
                'PASSWORD': config('MYSQL_PASSWORD', default=''),
                'HOST': config('MYSQL_HOST', default='127.0.0.1'),
                'PORT': config('MYSQL_PORT', default='3306'),
                'OPTIONS': {
                    'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
                },
            }
        }

# Custom User Model
AUTH_USER_MODEL = 'accounts.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Kampala'
USE_I18N = True
USE_TZ = True

# Allow Replit proxy to embed the app in its preview iframe
X_FRAME_OPTIONS = 'SAMEORIGIN'

# Trust all HTTPS origins for CSRF (covers *.replit.dev and *.repl.co)
CSRF_TRUSTED_ORIGINS = [
    'https://*.replit.dev',
    'https://*.repl.co',
    'https://*.replit.app',
    'http://localhost:8000',
]

# Static files
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# Leaflet, MarkerCluster and Leaflet.heat are vendored under static/vendor so
# the map UI keeps working without a CDN connection. Base tiles are fetched by
# our own proxy (see core.views.map_tile), which sends the User-Agent that the
# OpenStreetMap/Carto usage policies require.
MAP_TILE_USER_AGENT = config(
    'MAP_TILE_USER_AGENT',
    default='UPCDAS/1.0 (Uganda Police Force, Criminal Investigations Directorate;'
            ' contact: upcdas@upf.go.ug)',
)
MAP_TILE_TIMEOUT = config('MAP_TILE_TIMEOUT', default=8, cast=int)
# After a failed upstream lookup, serve the local fallback for this many seconds
# before trying the network again. This keeps the offline map responsive.
MAP_TILE_RETRY_SECONDS = config('MAP_TILE_RETRY_SECONDS', default=20, cast=int)

# Media files
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# YoolaSMS delivery settings. Keep credentials in the environment, never in source control.
YOOLASMS_API_KEY = config('YOOLASMS_API_KEY', default='')
YOOLASMS_CALLBACK_SECRET = config('YOOLASMS_CALLBACK_SECRET', default='')
YOOLASMS_SENDER = config('YOOLASMS_SENDER', default='YoolaSMS')
YOOLASMS_SANDBOX = config('YOOLASMS_SANDBOX', default=False, cast=bool)

# Crispy Forms
CRISPY_ALLOWED_TEMPLATE_PACKS = 'bootstrap5'
CRISPY_TEMPLATE_PACK = 'bootstrap5'

# Authentication
LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/analytics/dashboard/'
LOGOUT_REDIRECT_URL = '/accounts/login/'

# Django REST Framework
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
    ],
}

# Session
SESSION_COOKIE_AGE = 86400  # 24 hours
# Saving on every request writes the session row for every map tile request,
# which is unnecessary DB load and can lock SQLite during map panning.
SESSION_SAVE_EVERY_REQUEST = False

# Optional local language model for CID brief drafting. When no provider is
# configured (or the service is offline) the brief writer uses its built-in
# narrative template, so report generation never depends on the network.
INTELLIGENCE_LLM_PROVIDER = config('INTELLIGENCE_LLM_PROVIDER', default='')
INTELLIGENCE_LLM_MODEL = config('INTELLIGENCE_LLM_MODEL', default='llama3.2:1b')
INTELLIGENCE_LLM_URL = config('INTELLIGENCE_LLM_URL', default='http://127.0.0.1:11434')
INTELLIGENCE_LLM_TIMEOUT = config('INTELLIGENCE_LLM_TIMEOUT', default=20, cast=int)
