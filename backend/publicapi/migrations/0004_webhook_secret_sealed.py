"""Webhook signing secrets stop being stored readable: each is sealed with the link key.
See docs/decisions/0044."""

from django.db import migrations, models

from briefs import linktokens

BATCH = 500
PURPOSE = b"openoptimize webhook secrets"
# Written back for a turned-off webhook whose secret was sealed with a key that is gone.
UNREADABLE = "unreadable"


# The format is written out here, not imported from the model, so a later change to the model's
# helpers can't change what this migration does. Each secret is sealed as "<webhook id>:<secret>".
# The label is written out too. The sealing itself is `briefs.linktokens`, which this migration
# relies on staying as it is.
def _seal(hook_id, secret: str) -> str:
    return linktokens.seal(f"{hook_id}:{secret}", purpose=PURPOSE)


def _read(hook_id, sealed: str) -> str | None:
    opened = linktokens.unseal(sealed, purpose=PURPOSE)
    if opened is None:
        return None
    owner, _, secret = opened.partition(":")
    return secret if owner == str(hook_id) else None


def seal_secrets(apps, schema_editor):
    Webhook = apps.get_model("publicapi", "Webhook")
    # Every webhook in every workspace, on purpose: the migration converts the whole table.
    changed = []
    for hook in Webhook.objects.filter(secret__isnull=False).only("id", "secret").iterator(chunk_size=BATCH):
        hook.secret_sealed = _seal(hook.id, hook.secret)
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
    for hook in Webhook.objects.only("id", "secret_sealed", "revoked").iterator(chunk_size=BATCH):
        secret = _read(hook.id, hook.secret_sealed)
        if secret is None and hook.revoked is not None:
            # Turned off and unreadable: it can never sign again, so it needs no secret back.
            secret = UNREADABLE
        if secret is None:
            raise RuntimeError(
                f"Webhook {hook.id} holds a secret that cannot be read: it was sealed with a different link "
                "key, or is not its own. Set OPENOPTIMIZE_LINK_KEY (or DJANGO_SECRET_KEY, or the "
                "generated /data/secret_key) to the key it was made with, or turn the webhook off "
                "and undo this again."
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
