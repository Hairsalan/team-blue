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

# Version-controlled Keycloak realm definition (placeholders only, no secrets),
# used by "manage.py verify_identity_mappings" and the realm tests. Baked in from
# the extra build context "realm" (= keycloak/realm), so the container needs no
# bind mount and any Docker client can deploy it, including the Jenkins agent.
COPY --from=realm blueportal-realm.json /opt/blueportal/keycloak/blueportal-realm.json

# Build identification (Phase 6). Kept last, so a new value never invalidates
# the cached layers above. Shown in the page footer; "local" for developer builds.
ARG BLUEPORTAL_BUILD=local
ARG GIT_COMMIT=unknown
ENV BLUEPORTAL_BUILD=${BLUEPORTAL_BUILD}
LABEL org.opencontainers.image.title="BluePortal" \
      org.opencontainers.image.source="https://github.com/Hairsalan/team-blue" \
      org.opencontainers.image.revision="${GIT_COMMIT}" \
      org.opencontainers.image.version="${BLUEPORTAL_BUILD}"

EXPOSE 8000
CMD ["sh", "/app/docker/entrypoint.sh"]
