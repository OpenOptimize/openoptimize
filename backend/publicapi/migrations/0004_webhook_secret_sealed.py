"""Webhook signing secrets stop being stored readable: each is sealed with the link key.
See docs/decisions/0043."""

from django.db import migrations, models

from briefs import linktokens

BATCH = 500


def seal_secrets(apps, schema_editor):
    Webhook = apps.get_model("publicapi", "Webhook")
    # Every webhook in every workspace, on purpose: the migration converts the whole table.
    changed = []
    for hook in Webhook.objects.filter(secret__isnull=False).only("id", "secret").iterator(chunk_size=BATCH):
        hook.secret_sealed = linktokens.seal(hook.secret)
        hook.secret = None
        changed.append(hook)
        if len(changed) >= BATCH:
            Webhook.objects.bulk_update(changed, ["secret_sealed", "secret"])
            changed = []
    if changed:
        Webhook.objects.bulk_update(changed, ["secret_sealed", "secret"])


def unseal_secrets(apps, schema_editor):
    Webhook = apps.get_model("publicapi", "Webhook")
    changed = []
    for hook in Webhook.objects.only("id", "secret_sealed").iterator(chunk_size=BATCH):
        secret = linktokens.unseal(hook.secret_sealed)
        if secret is None:
            raise RuntimeError(
                "A webhook secret was sealed with a different link key, so it cannot be made readable "
                "again. Set OPENOPTIMIZE_LINK_KEY (or DJANGO_SECRET_KEY) to the key it was made with."
            )
        hook.secret = secret
        changed.append(hook)
        if len(changed) >= BATCH:
            Webhook.objects.bulk_update(changed, ["secret"])
            changed = []
    if changed:
        Webhook.objects.bulk_update(changed, ["secret"])


class Migration(migrations.Migration):
    dependencies = [
        ("publicapi", "0003_delivery_claimed_by"),
        ("briefs", "0011_share_link_token_sealed"),
    ]

    operations = [
        migrations.AddField(
            model_name="webhook",
            name="secret_sealed",
            field=models.CharField(editable=False, max_length=300, null=True),
        ),
        # Nullable, so the readable column can be emptied here and, when undoing, added back
        # empty before it is filled in again.
        migrations.AlterField(
            model_name="webhook",
            name="secret",
            field=models.CharField(max_length=80, null=True),
        ),
        migrations.RunPython(seal_secrets, unseal_secrets, elidable=False),
        migrations.RemoveField(model_name="webhook", name="secret"),
        migrations.AlterField(
            model_name="webhook",
            name="secret_sealed",
            field=models.CharField(editable=False, max_length=300),
        ),
    ]
