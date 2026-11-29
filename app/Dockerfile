# =============================================================
# BluePortal Django application image
# =============================================================

# ---------- Stage 1: build Python wheels (mysqlclient needs a C compiler) ----------
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential pkg-config default-libmysqlclient-dev \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip wheel --wheel-dir /wheels -r /tmp/requirements.txt

# ---------- Stage 2: small runtime image (no compiler) ----------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends libmariadb3 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /wheels /wheels
RUN pip install --no-index --find-links=/wheels /wheels/* && rm -rf /wheels

# Run as an unprivileged user, never as root.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin blueportal
WORKDIR /app
COPY --chown=blueportal:blueportal . /app
# Private document storage (a Docker volume is mounted here; a new volume
# inherits this owner and mode). Outside /app and never served by URL.
RUN chown blueportal:blueportal /app \
 && mkdir -p /var/lib/blueportal/documents \
 && chown blueportal:blueportal /var/lib/blueportal/documents \
 && chmod 750 /var/lib/blueportal/documents
USER blueportal

# Collect static files at build time (no database or real secret needed).
RUN DJANGO_SECRET_KEY=build-only-not-a-secret \
    BLUEPORTAL_OIDC_CLIENT_SECRET=build-only-not-a-secret \
    python manage.py collectstatic --noinput

EXPOSE 8000
CMD ["sh", "/app/docker/entrypoint.sh"]
