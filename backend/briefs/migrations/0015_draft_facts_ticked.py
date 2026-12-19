from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("briefs", "0014_folders_and_tags"),
    ]

    operations = [
        migrations.AddField(
            model_name="draft",
            name="facts_ticked",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
