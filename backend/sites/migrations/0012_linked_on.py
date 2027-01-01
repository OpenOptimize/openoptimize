from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sites", "0011_in_sitemap")]

    operations = [
        migrations.AddField(model_name="sitepage", name="linked_on", field=models.DateField(null=True)),
    ]
