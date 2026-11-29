# =============================================================
# BluePortal Keycloak image (identity provider, OpenID Connect)
# =============================================================
# Pre-built ("optimized") production image: build-time options are
# fixed here, so the container starts quickly with "start --optimized".

FROM quay.io/keycloak/keycloak:26.8.2 AS builder
ENV KC_DB=mysql \
    KC_HEALTH_ENABLED=true \
    KC_METRICS_ENABLED=false
RUN /opt/keycloak/bin/kc.sh build

FROM quay.io/keycloak/keycloak:26.8.2
COPY --from=builder /opt/keycloak/ /opt/keycloak/
ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
# --import-realm loads /opt/keycloak/data/import/*.json on first start only;
# an existing realm is never overwritten.
CMD ["start", "--optimized", "--import-realm"]
