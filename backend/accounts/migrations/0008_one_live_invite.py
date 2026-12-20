"""One live invite per email in a workspace (decision 0051).

Asking again always revoked the older link, but two people asking at once could each
leave one. Any such pair is settled first: the newest stays, the others are revoked.
"""

from django.db import migrations, models
from django.utils import timezone


def revoke_all_but_the_newest(apps, schema_editor):
    Invite = apps.get_model("accounts", "Invite")
    seen = set()
    for invite in Invite.objects.filter(accepted__isnull=True, revoked__isnull=True).order_by("-created", "-id"):
        key = (invite.workspace_id, invite.email)
        if key in seen:
            Invite.objects.filter(id=invite.id).update(revoked=timezone.now())
        seen.add(key)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0007_workspace_access"),
    ]

    operations = [
        migrations.RunPython(revoke_all_but_the_newest, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="invite",
            constraint=models.UniqueConstraint(
                condition=models.Q(("accepted__isnull", True), ("revoked__isnull", True)),
                fields=("workspace", "email"),
                name="one_live_invite_per_email",
            ),
        ),
    ]
