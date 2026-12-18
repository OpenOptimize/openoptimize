"""Share link tokens stop being stored readable: a hash to find the link, a sealed copy to
show it again. Links made before keep working. See docs/decisions/0042."""

from django.db import migrations, models

from briefs import linktokens

BATCH = 500


def seal_tokens(apps, schema_editor):
    ShareLink = apps.get_model("briefs", "ShareLink")
    # Every link in every workspace, on purpose: the migration converts the whole table.
    rows = ShareLink.objects.filter(token__isnull=False).only("id", "token")
    changed = []
    for link in rows.iterator(chunk_size=BATCH):
        link.token_hash = linktokens.hash_token(link.token)
        link.token_sealed = linktokens.seal(link.token)
        link.token = None
        changed.append(link)
        if len(changed) >= BATCH:
            ShareLink.objects.bulk_update(changed, ["token_hash", "token_sealed", "token"])
            changed = []
    if changed:
        ShareLink.objects.bulk_update(changed, ["token_hash", "token_sealed", "token"])


def unseal_tokens(apps, schema_editor):
    ShareLink = apps.get_model("briefs", "ShareLink")
    changed = []
    for link in ShareLink.objects.only("id", "token_hash", "token_sealed").iterator(chunk_size=BATCH):
        token = linktokens.unseal(link.token_sealed)
        if token is None:
            raise RuntimeError(
                "A share link was sealed with a different link key, so it cannot be made readable "
                "again. Set OPENOPTIMIZE_LINK_KEY (or DJANGO_SECRET_KEY) to the key it was made with."
            )
        if linktokens.hash_token(token) != link.token_hash:
            # Writing it back would give this link another link's token.
            raise RuntimeError(f"Share link {link.id} holds a sealed token that is not its own.")
        link.token = token
        changed.append(link)
        if len(changed) >= BATCH:
            ShareLink.objects.bulk_update(changed, ["token"])
            changed = []
    if changed:
        ShareLink.objects.bulk_update(changed, ["token"])


class Migration(migrations.Migration):
    dependencies = [
        ("briefs", "0010_job_progress_and_result"),
    ]

    operations = [
        migrations.AddField(
            model_name="sharelink",
            name="token_hash",
            field=models.CharField(editable=False, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="sharelink",
            name="token_sealed",
            field=models.CharField(editable=False, max_length=255, null=True),
        ),
        # Nullable and with no default, so the readable column can be emptied here and, when
        # undoing, added back empty before it is filled in again.
        migrations.AlterField(
            model_name="sharelink",
            name="token",
            field=models.CharField(max_length=64, null=True, unique=True),
        ),
        migrations.RunPython(seal_tokens, unseal_tokens, elidable=False),
        migrations.RemoveField(model_name="sharelink", name="token"),
        migrations.AlterField(
            model_name="sharelink",
            name="token_hash",
            field=models.CharField(editable=False, max_length=64, unique=True),
        ),
        migrations.AlterField(
            model_name="sharelink",
            name="token_sealed",
            field=models.CharField(editable=False, max_length=255),
        ),
    ]
