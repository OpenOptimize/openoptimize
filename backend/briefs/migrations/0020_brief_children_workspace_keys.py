"""Postgres refuses a row filed under another workspace than its brief (decision 0060).

Every row that holds both a workspace and a brief gets a second foreign key, on
(workspace_id, brief_id), to the brief's (workspace_id, id). Django has no composite
foreign key, so the keys are raw SQL. Before adding them, the upgrade looks for rows
that already break the rule and stops, naming them, rather than change anyone's data.
"""

from django.db import migrations, models

# (label, table) for every table that holds a workspace and a brief.
CHILDREN = (
    ("Draft", "briefs_draft"),
    ("Upload", "briefs_upload"),
    ("ShareLink", "briefs_sharelink"),
    ("BriefTag", "briefs_brieftag"),
    ("BriefAssignment", "accounts_briefassignment"),
)

# Named rows in the message: enough to find the pattern, not a flood.
SHOWN = 20


def key_name(table: str) -> str:
    return f"{table}_brief_same_workspace"


def refuse_mismatched_rows(apps, schema_editor):
    found, total = [], 0
    with schema_editor.connection.cursor() as cursor:
        for label, table in CHILDREN:
            cursor.execute(
                f'SELECT c."id", c."workspace_id", c."brief_id", b."workspace_id" '
                f'FROM "{table}" AS c JOIN "briefs_brief" AS b ON b."id" = c."brief_id" '
                f'WHERE c."workspace_id" <> b."workspace_id" ORDER BY c."id"'
            )
            rows = cursor.fetchall()
            total += len(rows)
            found += [
                f"{label} {row_id} is in workspace {workspace_id}, but its brief {brief_id} "
                f"is in workspace {brief_workspace_id}"
                for row_id, workspace_id, brief_id, brief_workspace_id in rows
            ]
    if found:
        more = f"\n  ...and {total - SHOWN} more" if total > SHOWN else ""
        raise RuntimeError(
            f"The upgrade stopped: {total} row(s) are filed under a different workspace from "
            "their brief, and nothing was changed.\n  "
            + "\n  ".join(found[:SHOWN])
            + more
            + "\nEach row must be in its brief's workspace. Decision 0060 in docs/decisions "
            "says how to find and fix them. Then run the upgrade again."
        )


ADD_KEYS = "\n".join(
    f'ALTER TABLE "{table}" ADD CONSTRAINT "{key_name(table)}" '
    f'FOREIGN KEY ("workspace_id", "brief_id") REFERENCES "briefs_brief" ("workspace_id", "id") '
    # Deferred to commit like every key Django makes, so loading fixtures and deleting a
    # workspace can still write rows in any order inside one transaction.
    "DEFERRABLE INITIALLY DEFERRED;"
    for _, table in CHILDREN
)
DROP_KEYS = "\n".join(
    f'ALTER TABLE "{table}" DROP CONSTRAINT "{key_name(table)}";' for _, table in CHILDREN
)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0008_one_live_invite"),
        ("briefs", "0019_brief_page"),
    ]

    operations = [
        migrations.RunPython(refuse_mismatched_rows, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="brief",
            constraint=models.UniqueConstraint(fields=("workspace", "id"), name="briefs_brief_workspace_id"),
        ),
        migrations.RunSQL(ADD_KEYS, DROP_KEYS),
    ]
