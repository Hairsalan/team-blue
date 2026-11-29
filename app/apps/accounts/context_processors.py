from .models import UserProfile
from .roles import Role


def identity(request):
    """Who is signed in, for the top bar and navigation (no permission decisions here)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"bp_identity": None}
    try:
        profile = user.bp_profile
    except UserProfile.DoesNotExist:
        profile = None
    roles = [r for r in Role.ALL if profile and r in (profile.roles or [])]
    name = user.get_full_name() or user.get_username()
    return {
        "bp_identity": {
            "username": user.get_username(),
            "name": name,
            "initials": "".join(part[:1] for part in name.split()[:2]).upper() or "?",
            "emp_no": profile.emp_no if profile else None,
            "roles": [{"code": r, "label": Role.LABELS[r]} for r in roles],
        }
    }
