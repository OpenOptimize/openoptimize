"""Access moves from the organisation to each workspace (decision 0051).

Nobody gains or loses access: every member gets member access to each workspace of
their organisation (one, on every install so far), and owners stay owners, who need no
row. Going back is refused once anyone holds a role 1.1 doesn't have, or has been
removed, since 1.1 would give them more than they have now.
"""

import django.db.models.deletion
import uuid
from django.db import migrations, models


def give_members_their_workspaces(apps, schema_editor):
    Membership = apps.get_model("accounts", "Membership")
    Workspace = apps.get_model("accounts", "Workspace")
    WorkspaceAccess = apps.get_model("accounts", "WorkspaceAccess")
    # Decision 0040, rule 1, as the tests check it: the workspaces, then the memberships,
    # before the rows that point at both.
    workspaces = list(Workspace.objects.order_by("id").values_list("id", flat=True))
    with schema_editor.connection.cursor() as cursor:
        for workspace_id in workspaces:
            cursor.execute('SELECT 1 FROM "accounts_workspace" WHERE "id" = %s FOR KEY SHARE', [workspace_id])
    list(Membership.objects.select_for_update(no_key=True).filter(role="member").order_by("id"))
    rows = []
    for membership in Membership.objects.filter(role="member").order_by("id"):
        for workspace in Workspace.objects.filter(organisation_id=membership.organisation_id).order_by("id"):
            rows.append(WorkspaceAccess(workspace=workspace, membership=membership, role="member"))
    WorkspaceAccess.objects.bulk_create(rows)


def _some_member_lacks_a_workspace(Membership, Workspace, WorkspaceAccess) -> bool:
    """Whether a member has no member row for some workspace of their organisation: 1.1
    would let them open it."""
    for membership in Membership.objects.filter(role="member"):
        have = set(
            WorkspaceAccess.objects.filter(membership=membership, role="member").values_list("workspace_id", flat=True)
        )
        every = set(Workspace.objects.filter(organisation_id=membership.organisation_id).values_list("id", flat=True))
        if every - have:
            return True
    return False


def refuse_to_widen_access(apps, schema_editor):
    Membership = apps.get_model("accounts", "Membership")
    Workspace = apps.get_model("accounts", "Workspace")
    WorkspaceAccess = apps.get_model("accounts", "WorkspaceAccess")
    Invite = apps.get_model("accounts", "Invite")
    if (
        _some_member_lacks_a_workspace(Membership, Workspace, WorkspaceAccess)
        or Membership.objects.filter(role="admin").exists()
        or Membership.objects.filter(suspended__isnull=False).exists()
        or WorkspaceAccess.objects.exclude(role="member").exists()
        or Invite.objects.filter(accepted__isnull=True, revoked__isnull=True, role__in=["admin", "viewer", "guest"]).exists()
    ):
        raise RuntimeError(
            "Some people are admins, viewers, guests, removed, or members of only some "
            "workspaces. Going back to 1.1 would give "
            "them more access than they have, so it is refused."
        )


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0006_user_session_epoch'),
        ('briefs', '0013_untouched_drafts_not_scored'),
    ]

    operations = [
        migrations.AddField(
            model_name='membership',
            name='suspended',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='invite',
            name='role',
            field=models.CharField(choices=[('owner', 'owner'), ('admin', 'admin'), ('member', 'member'), ('viewer', 'viewer'), ('guest', 'guest')], default='member', max_length=16),
        ),
        migrations.AlterField(
            model_name='membership',
            name='role',
            field=models.CharField(choices=[('owner', 'Owner'), ('admin', 'Admin'), ('member', 'Member')], default='member', max_length=16),
        ),
        migrations.CreateModel(
            name='BriefAssignment',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('brief', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='briefs.brief')),
                ('membership', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='assignments', to='accounts.membership')),
                ('workspace', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='accounts.workspace')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('brief', 'membership'), name='one_assignment_per_guest')],
            },
        ),
        migrations.CreateModel(
            name='WorkspaceAccess',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('role', models.CharField(choices=[('member', 'Member'), ('viewer', 'Viewer'), ('guest', 'Guest')], max_length=16)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('membership', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='access', to='accounts.membership')),
                ('workspace', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='accounts.workspace')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('workspace', 'membership'), name='one_access_per_workspace')],
            },
        ),
        migrations.RunPython(give_members_their_workspaces, refuse_to_widen_access),
    ]
