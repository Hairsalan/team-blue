"""
BluePortal's OpenID Connect authentication backend (Keycloak).

Built on mozilla-django-oidc, which handles the authorization-code flow,
state, nonce, PKCE and the ID token signature. This subclass adds:

- issuer, audience and authorized-party checks on the ID token;
- the OIDC rule that userinfo must describe the same subject as the ID token;
- identity matching by the immutable Keycloak subject ("sub");
- employee-number mapping validated against the read-only employees database
  (must exist; may not be claimed by another account);
- exact role-to-group synchronisation at every sign-in and session refresh;
- user-facing error messages and audit events for every rejected sign-in.
"""

import logging

import jwt
import requests
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import SuspiciousOperation
from django.db import transaction
from django.utils import timezone
from mozilla_django_oidc.auth import OIDCAuthenticationBackend

from apps.audit.services import Category, Outcome, record
from apps.hr.models import Employee

from .models import UserProfile
from .roles import portal_roles
from .services import apply_roles

logger = logging.getLogger("blueportal.auth")

ROLES_CLAIM = "bp_roles"
EMPLOYEE_NUMBER_CLAIM = "employee_number"

REJECTION_MESSAGES = {
    "token_invalid": "Sign-in could not be verified. Please try again.",
    "provider_unavailable": "The sign-in service is not responding. Please try again in a moment.",
    "missing_identity": "Your sign-in did not include the required identity information.",
    "no_role": "Your account has no BluePortal role. Ask an administrator to assign one.",
    "invalid_mapping": "Your account's employee number is not valid. Ask an administrator to correct it.",
    "unknown_employee": "Your account is linked to an employee number that does not exist. Ask an administrator to correct it.",
    "duplicate_mapping": "Your employee number is already linked to another account. Ask an administrator to correct it.",
    "missing_mapping": "Employee accounts must be linked to an employee record. Ask an administrator to add your employee number.",
    "access_disabled": "Your BluePortal access has been disabled by an administrator.",
}


class LoginRejected(SuspiciousOperation):
    """Sign-in refused for a known reason (already explained to the user and audited)."""


class BluePortalOIDCBackend(OIDCAuthenticationBackend):
    # ------------------------------------------------------------------ flow
    def authenticate(self, request, **kwargs):
        try:
            return super().authenticate(request, **kwargs)
        except LoginRejected:
            return None
        except (SuspiciousOperation, jwt.PyJWTError) as exc:
            self._note_rejection("token_invalid", str(exc))
            return None
        except requests.RequestException as exc:
            self._note_rejection("provider_unavailable", exc.__class__.__name__)
            return None

    def verify_token(self, token, **kwargs):
        payload = super().verify_token(token, **kwargs)  # signature, expiry, nonce
        if payload.get("iss") != settings.OIDC_OP_ISSUER:
            raise SuspiciousOperation("ID token issuer mismatch")
        audience = payload.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if self.OIDC_RP_CLIENT_ID not in audiences:
            raise SuspiciousOperation("ID token audience mismatch")
        if payload.get("azp", self.OIDC_RP_CLIENT_ID) != self.OIDC_RP_CLIENT_ID:
            raise SuspiciousOperation("ID token authorized party mismatch")
        return payload

    def get_userinfo(self, access_token, id_token, payload):
        claims = super().get_userinfo(access_token, id_token, payload)
        if not claims.get("sub") or claims.get("sub") != payload.get("sub"):
            # Called inside the library's own SuspiciousOperation handler, which
            # would swallow a plain exception silently: reject explicitly (audited).
            self._reject("token_invalid", "userinfo subject does not match the ID token")
        return claims

    # ---------------------------------------------------------------- claims
    def verify_claims(self, claims):
        self._claims_username = claims.get("preferred_username", "")
        if not claims.get("sub") or not claims.get("preferred_username"):
            self._reject("missing_identity")

        roles = portal_roles(claims.get(ROLES_CLAIM))
        if not roles:
            self._reject("no_role")

        emp_no = None
        raw = claims.get(EMPLOYEE_NUMBER_CLAIM)
        if isinstance(raw, list):
            raw = raw[0] if len(raw) == 1 else None if not raw else "invalid"
        if raw not in (None, ""):
            raw = str(raw).strip()
            if not raw.isdigit() or len(raw) > 9:
                self._reject("invalid_mapping", raw)
            emp_no = int(raw)
            if not Employee.objects.filter(pk=emp_no).exists():
                self._reject("unknown_employee", emp_no)
            other_accounts = (
                UserProfile.objects.filter(emp_no=emp_no)
                .exclude(keycloak_sub=claims["sub"])
                # The same username re-created in Keycloak is the same account (re-linked below).
                .exclude(user__username=claims["preferred_username"][:150])
            )
            if other_accounts.exists():
                self._reject("duplicate_mapping", emp_no)
        if "employee" in roles and emp_no is None:
            self._reject("missing_mapping")

        self._verified = {"roles": roles, "emp_no": emp_no}
        return True

    # ----------------------------------------------------------------- users
    def filter_users_by_claims(self, claims):
        users = self.UserModel.objects.filter(bp_profile__keycloak_sub=claims["sub"])
        if users.exists():
            return users
        # Same Keycloak username with a new subject: the account was re-created
        # in Keycloak (e.g. realm re-import). Re-link it and record that we did.
        by_name = self.UserModel.objects.filter(username=claims["preferred_username"][:150])
        if by_name.exists():
            user = by_name.get()
            UserProfile.objects.update_or_create(user=user, defaults={"keycloak_sub": claims["sub"]})
            record(category=Category.AUTHENTICATION, action="identity_relinked", request=self.request,
                   actor=user, detail={"reason": "new Keycloak subject for existing username"})
        return by_name

    @transaction.atomic
    def create_user(self, claims):
        user = self.UserModel(username=claims["preferred_username"][:150])
        user.set_unusable_password()  # no password login: Keycloak only
        user.save()
        UserProfile.objects.create(user=user, keycloak_sub=claims["sub"])
        return self._sync_user(user, claims, created=True)

    def update_user(self, user, claims, created=False):
        # Checked before the transaction, so the audit event of a refusal is kept.
        if not user.is_active:
            self._reject("access_disabled", user.get_username())
        return self._sync_user(user, claims, created)

    @transaction.atomic
    def _sync_user(self, user, claims, created):
        verified = self._verified
        profile, _ = UserProfile.objects.get_or_create(user=user, defaults={"keycloak_sub": claims["sub"]})

        user.first_name = (claims.get("given_name") or "")[:150]
        user.last_name = (claims.get("family_name") or "")[:150]
        user.email = (claims.get("email") or "")[:254]
        user.save(update_fields=["first_name", "last_name", "email"])

        old_roles, old_emp = sorted(profile.roles or []), profile.emp_no
        roles_changed = apply_roles(user, verified["roles"])
        profile.roles = verified["roles"]
        profile.emp_no = verified["emp_no"]
        profile.last_synced_at = timezone.now()
        profile.save()

        if not created and old_emp != profile.emp_no:
            record(category=Category.ADMINISTRATION, action="employee_mapping_changed", request=self.request,
                   actor=user, target_emp_no=profile.emp_no, detail={"from": old_emp, "to": profile.emp_no})
        if not created and roles_changed and old_roles != sorted(verified["roles"]):
            record(category=Category.ADMINISTRATION, action="roles_changed", request=self.request, actor=user,
                   detail={"from": old_roles, "to": verified["roles"]})
        return user

    def get_user(self, user_id):
        """Session lookup on every request: a disabled user is signed out immediately."""
        user = super().get_user(user_id)
        return user if user is not None and user.is_active else None

    # --------------------------------------------------------------- helpers
    def _note_rejection(self, reason, detail=""):
        """Log, audit and explain a refused sign-in (without raising)."""
        request = getattr(self, "request", None)
        username = getattr(self, "_claims_username", "")
        logger.warning("Sign-in rejected (%s) for %r: %s", reason, username, detail)
        record(category=Category.AUTHENTICATION, action="login", outcome=Outcome.DENIED, request=request,
               actor_username=username, detail={"reason": reason, "detail": str(detail)[:200]})
        if request is not None:
            messages.error(request, REJECTION_MESSAGES[reason], extra_tags="auth")

    def _reject(self, reason, detail=""):
        self._note_rejection(reason, detail)
        raise LoginRejected(reason)
