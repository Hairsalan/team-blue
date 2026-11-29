"""
Isolated settings for the automated test suite.

Safety model - tests can never touch the real data:

1. Both database aliases point ONLY at throw-away databases
   (test_blueportal, test_blueportal_employees). The real names
   "blueportal" and "employees" do not appear here at all.
2. Tests connect as a dedicated MySQL user (blueportal_test) that has
   privileges on those two test databases and NOTHING else. MySQL itself
   refuses any access to the real "employees" or "blueportal" databases.
3. check_test_databases() refuses to start if a database name or user is
   unsafe; the test runner repeats the check before creating databases.

Run with:  docker compose run --rm tests
"""

from .settings import *  # noqa: F401,F403
from .settings import APP_DB_NAME, APP_DB_USER, DB_HOST, DB_PORT, EMPLOYEES_DB_NAME, env, env_required
from .test_safety import check_test_databases

BLUEPORTAL_TEST_SETTINGS = True

# Small fixtures must be inserted into the isolated HR test database.
HR_DATA_WRITABLE = True

TEST_DB_USER = env("BLUEPORTAL_TEST_DB_USER", "blueportal_test")
TEST_DB_PASSWORD = env_required("BLUEPORTAL_TEST_DB_PASSWORD")


def _test_database(name):
    return {
        "ENGINE": "django.db.backends.mysql",
        "NAME": name,
        "USER": TEST_DB_USER,
        "PASSWORD": TEST_DB_PASSWORD,
        "HOST": DB_HOST,
        "PORT": DB_PORT,
        "OPTIONS": {"charset": "utf8mb4"},
        "TEST": {"NAME": name, "CHARSET": "utf8mb4", "COLLATION": "utf8mb4_0900_ai_ci"},
    }


DATABASES = {
    "default": _test_database("test_blueportal"),
    "employees": _test_database("test_blueportal_employees"),
}

PROTECTED_DATABASE_NAMES = {APP_DB_NAME, EMPLOYEES_DB_NAME}
FORBIDDEN_TEST_DB_USERS = {APP_DB_USER, "root"}

check_test_databases(
    DATABASES,
    protected_names=PROTECTED_DATABASE_NAMES,
    forbidden_users=FORBIDDEN_TEST_DB_USERS,
)

# Tests must not share cached results between each other: both tiers are off by
# default. The Redis tests (apps/core/tests/test_redis_cache.py) switch to
# REDIS_TEST_CACHE: a separate Redis ACL user that can only touch keys starting
# with "blueportal-test:" (never the application's "blueportal:" keys), in
# Redis database 1. Without REDIS_HOST those tests are skipped.
_DUMMY = {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}
CACHES = {"default": _DUMMY, "fallback": _DUMMY}

from .settings import REDIS_HOST, _redis_cache  # noqa: E402

REDIS_TEST_CACHE = (_redis_cache(env("REDIS_TEST_USERNAME", "blueportal_test"), "REDIS_TEST_PASSWORD", 1, "blueportal-test")
                    if REDIS_HOST else None)
if REDIS_TEST_CACHE and "//blueportal_test:" not in REDIS_TEST_CACHE["LOCATION"]:
    raise RuntimeError("The tests must use the restricted Redis user blueportal_test.")
REDIS_RETRY_SECONDS = 2

# No collectstatic manifest needed in tests.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only; test data

# Uploaded test documents go to a throw-away directory, never the real volume.
import tempfile  # noqa: E402

DOCUMENT_STORAGE_ROOT = tempfile.mkdtemp(prefix="bp-test-documents-")

# Tests never contact Keycloak: token, key and userinfo calls are simulated.
# Unroutable ".test" host names make any accidental network call fail loudly.
KEYCLOAK_PUBLIC_URL = "https://keycloak.invalid.test"
KEYCLOAK_INTERNAL_URL = "https://keycloak-internal.invalid.test"
# The HTTPS hardening of the runtime settings (SSL redirect, Secure + __Host-
# cookies, HSTS, proxy header) is kept; test requests use SecureClient.
_TEST_REALM = f"{KEYCLOAK_PUBLIC_URL}/realms/blueportal"
_TEST_INTERNAL = f"{KEYCLOAK_INTERNAL_URL}/realms/blueportal"
OIDC_OP_ISSUER = _TEST_REALM
OIDC_OP_AUTHORIZATION_ENDPOINT = f"{_TEST_REALM}/protocol/openid-connect/auth"
OIDC_OP_LOGOUT_ENDPOINT = f"{_TEST_REALM}/protocol/openid-connect/logout"
OIDC_OP_TOKEN_ENDPOINT = f"{_TEST_INTERNAL}/protocol/openid-connect/token"
OIDC_OP_USER_ENDPOINT = f"{_TEST_INTERNAL}/protocol/openid-connect/userinfo"
OIDC_OP_JWKS_ENDPOINT = f"{_TEST_INTERNAL}/protocol/openid-connect/certs"
KEYCLOAK_ADMIN_CONSOLE_URL = f"{KEYCLOAK_PUBLIC_URL}/admin/master/console/#/blueportal/users"
KEYCLOAK_ACCOUNT_URL = f"{_TEST_REALM}/account/"
OIDC_RP_CLIENT_SECRET = "test-only-client-secret"
