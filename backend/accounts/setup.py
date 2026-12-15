"""Create the first owner for an OpenOptimize installation."""

from django.db import connection, transaction

from .models import Membership, Organisation, User, Workspace


@transaction.atomic
def create_first_owner(
    email: str, password: str, name: str, workspace_name: str
) -> tuple[User, Workspace] | None:
    # Browser and command-line setup must agree on who gets to become the first owner.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [7_061_001])
    if User.objects.exists():
        return None
    user = User.objects.create_user(email, password, name=name)
    organisation = Organisation.objects.create(name=workspace_name)
    workspace = Workspace.objects.create(organisation=organisation, name=workspace_name)
    Membership.objects.create(user=user, organisation=organisation, role=Membership.Role.OWNER)
    return user, workspace
