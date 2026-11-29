"""
BluePortal runtime settings.

Every secret and environment-specific value comes from environment variables
(see the project-level .env.example). Nothing secret is stored in this file.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Environment helpers
# ---------------------------------------------------------------------------
def env(name, default=None):
    return os.environ.get(name, default)


def env_required(name):
    value = os.environ.get(name)
    if not value:
        raise ImproperlyConfigured(
            f"Environment variable {name} is required. See .env.example in the project root."
        )
    return value


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
SECRET_KEY = env_required("DJANGO_SECRET_KEY")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    # Django framework (auth/sessions are used by Keycloak SSO in Phase 3)
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # BluePortal modules
    "apps.core",
    "apps.hr",
    "apps.dashboard",
    "apps.directory",
    "apps.departments",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "blueportal.urls"
WSGI_APPLICATION = "blueportal.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.portal",
            ],
        },
    },
]


# ---------------------------------------------------------------------------
# Databases
#
#   default    -> "blueportal": Django-managed application tables (migrations).
#   employees  -> "employees": the ORIGINAL datacharmer/test_db data, accessed
#                 through unmanaged, read-only models (apps.hr).
#
# Both connect as the restricted application user, which MySQL only allows to
# READ the employees database. The employees connection is additionally
# opened as a READ ONLY session, so any write is rejected by the server even
# if privileges were ever misconfigured.
#
# Query tuning for this session only: semijoin=off makes MySQL evaluate the
# directory's EXISTS filters per employee in primary-key order, so a page of
# 25 rows stops after ~25 lookups instead of joining and sorting 240,000 rows
# (measured with EXPLAIN ANALYZE: 1,114 ms -> 0.13 ms; see docs/database.md).
# ---------------------------------------------------------------------------
DB_HOST = env("BLUEPORTAL_DB_HOST", "mysql")
DB_PORT = env("BLUEPORTAL_DB_PORT", "3306")
APP_DB_NAME = env("BLUEPORTAL_DB_NAME", "blueportal")
APP_DB_USER = env("BLUEPORTAL_DB_USER", "blueportal_app")
APP_DB_PASSWORD = env("BLUEPORTAL_DB_PASSWORD", "")
EMPLOYEES_DB_NAME = env("EMPLOYEES_DB_NAME", "employees")

if APP_DB_NAME == EMPLOYEES_DB_NAME:
    raise ImproperlyConfigured("BLUEPORTAL_DB_NAME must not be the original employees database.")

EMPLOYEES_SESSION_INIT = "SET SESSION transaction_read_only = ON, SESSION optimizer_switch = 'semijoin=off'"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": APP_DB_NAME,
        "USER": APP_DB_USER,
        "PASSWORD": APP_DB_PASSWORD,
        "HOST": DB_HOST,
        "PORT": DB_PORT,
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"charset": "utf8mb4"},
    },
    "employees": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": EMPLOYEES_DB_NAME,
        "USER": APP_DB_USER,
        "PASSWORD": APP_DB_PASSWORD,
        "HOST": DB_HOST,
        "PORT": DB_PORT,
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": EMPLOYEES_SESSION_INIT,
        },
    },
}

DATABASE_ROUTERS = ["blueportal.db_routers.HRDataRouter"]

# The HR models are unmanaged and must never get migrations.
MIGRATION_MODULES = {"hr": None}

# ORM-level guard: unmanaged HR models refuse save/update/delete unless this is
# True. Only the isolated test settings enable it (to load small fixtures).
HR_DATA_WRITABLE = False

# Tests may only run with blueportal.settings_test (enforced by the runner).
BLUEPORTAL_TEST_SETTINGS = False
TEST_RUNNER = "blueportal.test_runner.BluePortalTestRunner"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# Caching: Django's built-in database cache (a table in "blueportal"), shared
# by all gunicorn workers and kept across restarts - no Redis needed. The
# employees data is read-only, so cached statistics and counts stay accurate.
# "manage.py warm_hr_cache" pre-computes them at container start-up.
# ---------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "bp_cache",
        "OPTIONS": {"MAX_ENTRIES": 5000},
    }
}
HR_STATS_CACHE_SECONDS = int(env("HR_STATS_CACHE_SECONDS", str(24 * 3600)))

DIRECTORY_PAGE_SIZES = (25, 50, 100)


# ---------------------------------------------------------------------------
# Authentication (Keycloak OIDC arrives in Phase 3)
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# ---------------------------------------------------------------------------
# Static files (served by WhiteNoise; Caddy fronts the app from Phase 4)
# ---------------------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}


# ---------------------------------------------------------------------------
# Security headers. HTTPS-only settings (SECURE_SSL_REDIRECT, secure cookies,
# HSTS) are enabled in Phase 4, when Caddy terminates TLS.
# ---------------------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True


# ---------------------------------------------------------------------------
# Logging to stdout (visible with "docker compose logs app")
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
}
