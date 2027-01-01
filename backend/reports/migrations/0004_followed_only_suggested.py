"""0003 made this column itself for a while, so a database may have it already."""

from django.db import migrations, models

TABLE = "reports_followedsearch"


class Migration(migrations.Migration):
    dependencies = [("reports", "0003_followed_searches")]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    [
                        f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS only_suggested boolean NOT NULL DEFAULT false",
                        # As Django makes one: the default is the model's.
                        f"ALTER TABLE {TABLE} ALTER COLUMN only_suggested DROP DEFAULT",
                    ],
                    f"ALTER TABLE {TABLE} DROP COLUMN only_suggested",
                )
            ],
            state_operations=[
                migrations.AddField("followedsearch", "only_suggested", models.BooleanField(default=False))
            ],
        )
    ]
