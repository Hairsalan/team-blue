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
# Public HTTPS address (served by Caddy). 127.0.0.1 is only for the container's
# internal healthcheck; the app port is not published on the host.
BLUEPORTAL_PUBLIC_URL = env("BLUEPORTAL_PUBLIC_URL", "https://blueportal.localhost").rstrip("/")
# Which build is running (set in the image by the Jenkins pipeline; "local" otherwise).
BLUEPORTAL_BUILD = env("BLUEPORTAL_BUILD", "local")
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "blueportal.localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = [BLUEPORTAL_PUBLIC_URL]

INSTALLED_APPS = [
    # Django framework (auth/sessions are used by Keycloak SSO in Phase 3)
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "mozilla_django_oidc",
    # BluePortal modules ("hr" before "accounts": role permissions reference HR models)
    "apps.core",
    "apps.hr",
    "apps.audit",
    "apps.accounts",
    "apps.dashboard",
    "apps.directory",
    "apps.departments",
    "apps.tickets",
    "apps.documents",
    "apps.administration",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Content-Security-Policy and Permissions-Policy on every response (Phase 7).
    "apps.core.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every view requires sign-in unless explicitly marked @login_not_required.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "apps.accounts.middleware.SessionHintMiddleware",
    # Silently re-checks the Keycloak session (and re-syncs roles) every few minutes.
    "mozilla_django_oidc.middleware.SessionRefresh",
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
                "apps.accounts.context_processors.identity",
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
# Caching (Phase 8): Redis is the primary cache, the MySQL table bp_cache the
# durable second tier and outage fallback (see apps/core/caching.py). Only
# non-sensitive, role-independent data is cached. Redis is reached on the
# private Docker network with its own least-privilege ACL user; the password
# comes from .env. Without REDIS_HOST the app works as before (MySQL cache only).
REDIS_HOST = env("REDIS_HOST", "")
REDIS_RETRY_SECONDS = int(env("REDIS_RETRY_SECONDS", "30"))
# Consecutive failures double the pause up to this limit (see apps/core/caching.py).
REDIS_MAX_RETRY_SECONDS = int(env("REDIS_MAX_RETRY_SECONDS", "300"))


def _redis_cache(username, password_var, db, key_prefix):
    from urllib.parse import quote

    password = env(password_var, "")
    return {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"redis://{quote(username)}:{quote(password)}@{REDIS_HOST}:{env('REDIS_PORT', '6379')}/{db}",
        "KEY_PREFIX": key_prefix,
        "TIMEOUT": 3600,
        # Short timeouts: a missing Redis must cost milliseconds, not seconds.
        "OPTIONS": {"socket_connect_timeout": 0.5, "socket_timeout": 0.5, "health_check_interval": 30},
    }


CACHES = {
    "default": (_redis_cache(env("REDIS_USERNAME", "blueportal"), "REDIS_PASSWORD", 0, "blueportal")
                if REDIS_HOST else {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}),
    "fallback": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "bp_cache",
        "OPTIONS": {"MAX_ENTRIES": 5000},
    },
}
# Time to live of cached HR statistics, reference data and counts. The original
# employees data never changes, so a long TTL is safe; it bounds memory use.
HR_STATS_CACHE_SECONDS = int(env("HR_STATS_CACHE_SECONDS", str(24 * 3600)))
# Ticket status counts change with every request, so they are invalidated on
# change and additionally expire quickly.
TICKET_COUNTS_CACHE_SECONDS = int(env("TICKET_COUNTS_CACHE_SECONDS", "300"))

DIRECTORY_PAGE_SIZES = (25, 50, 100)


# ---------------------------------------------------------------------------
# HR document repository (Phase 5)
#
# Files live in a private Docker volume mounted only into the app container.
# There is deliberately no MEDIA_URL route: the only way to read a file is the
# permission-checked download view. Metadata is stored in "blueportal".
# ---------------------------------------------------------------------------
DOCUMENT_STORAGE_ROOT = env("DOCUMENT_STORAGE_ROOT", "/var/lib/blueportal/documents")
DOCUMENT_MAX_UPLOAD_BYTES = int(float(env("DOCUMENT_MAX_UPLOAD_MB", "10")) * 1024 * 1024)
FILE_UPLOAD_MAX_MEMORY_SIZE = 2_621_440          # larger uploads are buffered in a temporary file
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o750
DATA_UPLOAD_MAX_NUMBER_FILES = 1                 # one document per upload request


# ---------------------------------------------------------------------------
# Authentication: Keycloak single sign-on (OpenID Connect, authorization code
# flow with PKCE). There is no password login in BluePortal itself.
# ---------------------------------------------------------------------------
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.BluePortalOIDCBackend"]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:index"
LOGIN_REDIRECT_URL_FAILURE = "/accounts/login/?failed=1"

# Since Phase 4 the browser AND the server-to-server calls use the same public
# HTTPS URL through Caddy, so there is exactly one issuer and every call is TLS.
KEYCLOAK_PUBLIC_URL = env("KEYCLOAK_PUBLIC_URL", "https://sso.blueportal.localhost").rstrip("/")
KEYCLOAK_INTERNAL_URL = env("KEYCLOAK_INTERNAL_URL", KEYCLOAK_PUBLIC_URL).rstrip("/")
KEYCLOAK_REALM = env("KEYCLOAK_REALM", "blueportal")
_PUBLIC_REALM = f"{KEYCLOAK_PUBLIC_URL}/realms/{KEYCLOAK_REALM}"
_INTERNAL_REALM = f"{KEYCLOAK_INTERNAL_URL}/realms/{KEYCLOAK_REALM}"

OIDC_OP_ISSUER = _PUBLIC_REALM  # checked against the "iss" claim of every ID token
OIDC_OP_AUTHORIZATION_ENDPOINT = f"{_PUBLIC_REALM}/protocol/openid-connect/auth"
OIDC_OP_LOGOUT_ENDPOINT = f"{_PUBLIC_REALM}/protocol/openid-connect/logout"
OIDC_OP_TOKEN_ENDPOINT = f"{_INTERNAL_REALM}/protocol/openid-connect/token"
OIDC_OP_USER_ENDPOINT = f"{_INTERNAL_REALM}/protocol/openid-connect/userinfo"
OIDC_OP_JWKS_ENDPOINT = f"{_INTERNAL_REALM}/protocol/openid-connect/certs"
KEYCLOAK_ADMIN_CONSOLE_URL = f"{KEYCLOAK_PUBLIC_URL}/admin/master/console/#/{KEYCLOAK_REALM}/users"
KEYCLOAK_ACCOUNT_URL = f"{_PUBLIC_REALM}/account/"

OIDC_RP_CLIENT_ID = env("OIDC_RP_CLIENT_ID", "blueportal-web")
OIDC_RP_CLIENT_SECRET = env_required("BLUEPORTAL_OIDC_CLIENT_SECRET")
OIDC_RP_SIGN_ALGO = "RS256"
OIDC_RP_SCOPES = "openid profile email"
OIDC_USE_NONCE = True
OIDC_USE_PKCE = True
OIDC_PKCE_CODE_CHALLENGE_METHOD = "S256"
OIDC_STORE_ID_TOKEN = True          # needed as id_token_hint for single logout
OIDC_STORE_ACCESS_TOKEN = False
OIDC_CREATE_USER = True
OIDC_TIMEOUT = 10
# TLS verification of the back channel is always ON. With Caddy's local CA the
# trust anchor is its exported public root certificate; otherwise the system CAs.
OIDC_VERIFY_SSL = env("OIDC_CA_BUNDLE", "") or True
# After sign-in, only https "next" URLs are followed.
OIDC_REDIRECT_REQUIRE_HTTPS = True
# Re-validate the Keycloak session (and re-sync roles) every 5 minutes.
OIDC_RENEW_ID_TOKEN_EXPIRY_SECONDS = 300
OIDC_EXEMPT_URLS = ["accounts:login", "accounts:logout", "accounts:logged_out", "core:healthz"]

# ---------------------------------------------------------------------------
# Sessions: server-side (database), 1 hour of inactivity, gone when the
# browser closes. Django rotates the session key at login (no fixation).
# Cookies are Secure (HTTPS only) with the "__Host-" prefix: the browser then
# also guarantees they are host-only, path "/", and never set over HTTP.
# ---------------------------------------------------------------------------
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SESSION_COOKIE_NAME = "__Host-bp_session" if SESSION_COOKIE_SECURE else "bp_session"
CSRF_COOKIE_NAME = "__Host-csrftoken" if SESSION_COOKIE_SECURE else "csrftoken"
SESSION_COOKIE_AGE = int(env("SESSION_IDLE_SECONDS", "3600"))
SESSION_SAVE_EVERY_REQUEST = True       # sliding inactivity timeout
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# ---------------------------------------------------------------------------
# HTTPS behind the Caddy reverse proxy (Phase 4)
#
# Caddy terminates TLS and sets X-Forwarded-Proto itself (it ignores any value
# sent by the browser). The app port is not published, so only containers on
# the private Docker network - in practice Caddy - can reach Django, which is
# what makes trusting this header safe.
# ---------------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = False            # Caddy forwards the original Host header unchanged
SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", True)   # defence in depth; Caddy redirects first
SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]  # internal container healthcheck (plain HTTP, no data)
SECURE_HSTS_SECONDS = int(env("DJANGO_HSTS_SECONDS", str(365 * 24 * 3600)))
SECURE_HSTS_INCLUDE_SUBDOMAINS = False  # only this host; never commit other *.localhost names
SECURE_HSTS_PRELOAD = False
#: Audit log client IP: take it from Caddy's X-Forwarded-For (see apps.audit.services).
BLUEPORTAL_TRUST_PROXY_CLIENT_IP = env_bool("BLUEPORTAL_TRUST_PROXY_CLIENT_IP", True)

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

#: Realm definition mounted read-only into the container (identity mapping checks).
KEYCLOAK_REALM_FILE = env("KEYCLOAK_REALM_FILE", "/opt/blueportal/keycloak/blueportal-realm.json")


# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# ---------------------------------------------------------------------------
# Static files (served by WhiteNoise inside the app; Caddy compresses and proxies)
# ---------------------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}


# ---------------------------------------------------------------------------
# Security headers (HTTPS-only settings are in the "HTTPS behind the Caddy
# reverse proxy" section above).
# ---------------------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Content Security Policy (Phase 7). Every script and stylesheet is a static
# file from this origin: the templates contain no inline <script>, no inline
# event handlers and no style="" attributes (chart sizes are set from data-*
# attributes by blueportal.js), so neither scripts nor styles need
# 'unsafe-inline'. form-action also allows Keycloak, because sign-in and
# sign-out forms end in a redirect to it. A test keeps the templates compatible.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    f"form-action 'self' {KEYCLOAK_PUBLIC_URL}",
    "frame-ancestors 'none'",
])
# Browser features BluePortal never uses are switched off for the whole site.
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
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
