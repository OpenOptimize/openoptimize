import secrets

from django.db import migrations, models

import briefs.models


def give_each_image_its_own_key(apps, schema_editor):
    # One key per row: a default would give every existing image the same one.
    Upload = apps.get_model("briefs", "Upload")
    for upload in Upload.objects.only("id").iterator():
        Upload.objects.filter(id=upload.id).update(key=secrets.token_urlsafe(24))


class Migration(migrations.Migration):
    dependencies = [("briefs", "0011_share_link_token_sealed")]

    operations = [
        migrations.AddField(
            model_name="upload",
            name="key",
            field=models.CharField(max_length=64, null=True),
        ),
        migrations.RunPython(give_each_image_its_own_key, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="upload",
            name="key",
            field=models.CharField(default=briefs.models.new_image_key, max_length=64),
        ),
    ]
