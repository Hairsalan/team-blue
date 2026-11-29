from apps.audit.services import Category, record


def on_login(sender, request, user, **kwargs):
    """Audit successful sign-ins (silent session refreshes do not log in again)."""
    roles = []
    profile = getattr(user, "bp_profile", None)
    if profile is not None:
        roles = profile.roles
    record(category=Category.AUTHENTICATION, action="login", request=request, actor=user,
           target_emp_no=getattr(profile, "emp_no", None), detail={"roles": roles})
