"""
Helpers that run BluePortal's real OpenID Connect flow in tests.

Everything on the Django side is real: the /oidc/authenticate/ redirect
(state, nonce, PKCE), the /oidc/callback/ view, the BluePortal backend
(issuer/audience/subject checks, employee mapping, role sync) and the
session. Only Keycloak's network answers are simulated: the token endpoint,
the ID-token signature check, and the userinfo endpoint.
"""

from contextlib import ExitStack
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.urls import reverse
from mozilla_django_oidc.auth import OIDCAuthenticationBackend


def claims_for(username, roles, emp_no=None, *, sub=None, **extra):
    claims = {
        "sub": sub or f"kc-sub-{username}",
        "preferred_username": username,
        "given_name": "Test",
        "family_name": username.split(".")[0].title(),
        "email": f"{username}@blueportal.test",
        "bp_roles": list(roles),
    }
    if emp_no is not None:
        claims["employee_number"] = str(emp_no)
    claims.update(extra)
    return claims


class OIDCFlow:
    """Drives a sign-in through the real Django views."""

    def __init__(self, client):
        self.client = client
        self.token_requests = []
        self.auth_params = None

    def start(self, next_url="/employees/"):
        response = self.client.get(reverse("oidc_authentication_init"), {"next": next_url})
        assert response.status_code == 302, response.status_code
        location = response["Location"]
        assert location.startswith(settings.OIDC_OP_AUTHORIZATION_ENDPOINT), location
        self.auth_params = {k: v[0] for k, v in parse_qs(urlparse(location).query).items()}
        return self.auth_params

    def finish(self, claims, *, id_token_claims=None, userinfo=None, follow=False, params=None):
        """Simulate Keycloak redirecting back with an authorization code."""
        state = self.auth_params["state"]
        nonce = self.auth_params.get("nonce")
        id_payload = {
            "iss": settings.OIDC_OP_ISSUER,
            "aud": settings.OIDC_RP_CLIENT_ID,
            "azp": settings.OIDC_RP_CLIENT_ID,
            "sub": claims["sub"],
            "nonce": nonce,
        }
        id_payload.update(id_token_claims or {})

        def fake_get_token(backend, payload):
            self.token_requests.append(dict(payload))
            return {"id_token": "test.id.token", "access_token": "test-access-token"}

        def fake_verify_token(backend, token, **kwargs):
            # The library's own signature/nonce check is simulated; the nonce
            # must still be the one Django generated for this sign-in.
            assert kwargs.get("nonce") == nonce
            return dict(id_payload)

        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(OIDCAuthenticationBackend, "get_token", fake_get_token))
            stack.enter_context(mock.patch.object(OIDCAuthenticationBackend, "verify_token", fake_verify_token))
            stack.enter_context(mock.patch.object(
                OIDCAuthenticationBackend, "get_userinfo", lambda backend, at, it, payload: dict(userinfo or claims)
            ))
            query = {"code": "test-authorization-code", "state": state}
            query.update(params or {})
            return self.client.get(reverse("oidc_authentication_callback"), query, follow=follow)

    def sign_in(self, claims, next_url="/employees/", **kwargs):
        self.start(next_url)
        return self.finish(claims, **kwargs)
