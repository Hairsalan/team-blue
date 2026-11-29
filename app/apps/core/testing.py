"""Test helpers shared by all modules."""

from django.test import Client


class SecureClient(Client):
    """A test client whose requests arrive exactly like real ones since Phase 4:
    over HTTPS (port 443) through Caddy, which sets X-Forwarded-Proto: https.

    The test settings keep the production HTTPS hardening (SSL redirect, Secure
    and __Host- cookies, HSTS, HTTPS CSRF origin checks), so a plain http
    request would be redirected. Use django.test.Client to simulate one.
    """

    def __init__(self, *args, **defaults):
        defaults.setdefault("HTTP_X_FORWARDED_PROTO", "https")
        super().__init__(*args, **defaults)

    def generic(self, method, path, *args, **kwargs):
        kwargs["secure"] = True  # https scheme and port 443, also for followed redirects
        return super().generic(method, path, *args, **kwargs)
