#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    # "manage.py test" always defaults to the isolated test settings, so the
    # test runner can never be pointed at the real databases by accident.
    default_settings = (
        "blueportal.settings_test"
        if len(sys.argv) > 1 and sys.argv[1] == "test"
        else "blueportal.settings"
    )
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", default_settings)
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
