"""Guards that make it impossible to run the test suite against real databases."""

from django.core.exceptions import ImproperlyConfigured

# Never valid as a test database, whatever the environment says.
ALWAYS_PROTECTED = {"employees", "blueportal", "mysql", "sys", "information_schema", "performance_schema"}


def check_test_databases(databases, *, protected_names=(), forbidden_users=()):
    """Raise ImproperlyConfigured unless every alias targets an isolated test database.

    A database is acceptable only if both its NAME and TEST NAME start with
    "test_", are not a protected (real) database, and it connects with a user
    other than the application or root user.
    """
    protected = ALWAYS_PROTECTED | set(protected_names)
    forbidden = set(forbidden_users)
    problems = []

    for alias, config in databases.items():
        test_name = (config.get("TEST") or {}).get("NAME")
        for label, name in (("NAME", config.get("NAME")), ("TEST NAME", test_name)):
            if not name:
                problems.append(f"{alias}: {label} must be set explicitly")
            elif name in protected:
                problems.append(f"{alias}: {label} '{name}' is a protected real database")
            elif not name.startswith("test_"):
                problems.append(f"{alias}: {label} '{name}' must start with 'test_'")
        if config.get("USER") in forbidden:
            problems.append(f"{alias}: tests must not connect as '{config.get('USER')}'")

    if problems:
        raise ImproperlyConfigured(
            "Unsafe test database configuration - refusing to continue:\n  - " + "\n  - ".join(problems)
        )
