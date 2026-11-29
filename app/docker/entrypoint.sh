#!/bin/sh
# BluePortal application container start-up.
set -eu

echo "[blueportal] Applying migrations to the application database (blueportal)..."
# Only the "default" (blueportal) database is migrated. The original employees
# database is never migrated: the router forbids it and the DB user is read-only.
python manage.py migrate --noinput
python manage.py createcachetable

# Pre-compute HR statistics in the background, so the web server is available
# immediately; the shared database cache fills within ~20 seconds.
(
  sleep 2
  python manage.py warm_hr_cache \
    || echo "[blueportal] WARNING: could not pre-compute HR statistics (is the employees database imported?)"
) &

echo "[blueportal] Starting gunicorn on port 8000..."
# Access log WITHOUT query strings (%(U)s = path only): OIDC callback and logout
# URLs carry one-time authorization codes and ID tokens that must not be logged.
# The client address is X-Forwarded-For as set by Caddy.
exec gunicorn blueportal.wsgi:application \
  --bind 0.0.0.0:8000 \
  --workers "${GUNICORN_WORKERS:-3}" \
  --timeout 60 \
  --access-logfile - \
  --access-logformat '%({x-forwarded-for}i)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(B)s %(M)sms' \
  --error-logfile -
