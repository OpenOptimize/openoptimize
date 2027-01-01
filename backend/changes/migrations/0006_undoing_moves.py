from collections import defaultdict

from django.db import migrations, models


def aliases(apps, schema_editor):
    """An address a page named as its own with a canonical never moved itself: it was part of a page that
    did. 0005 wrote those down as moves of their own, so an undo would have made them pages."""
    Move = apps.get_model("changes", "Move")
    PageUrl = apps.get_model("sites", "PageUrl")
    # Only what 0005 wrote: a move seen or made since has its day.
    wrote = Move.objects.filter(how="redirect", day=None, author=None, apart=False)
    along = list(
        wrote.filter(was__mark="canonical", was__urls=None).order_by("id").values("id", "workspace_id", "old_key")
    )
    for n in range(0, len(along), 500):
        some = along[n : n + 500]
        keys, spaces = {row["old_key"] for row in some}, {row["workspace_id"] for row in some}
        urls = PageUrl.objects.filter(workspace_id__in=spaces, key__in=keys)
        page_of = {(w, k): page for w, k, page in urls.values_list("workspace_id", "key", "page_id")}
        pages = set(page_of.values())
        on = {
            (w, k): page
            for w, k, page in PageUrl.objects.filter(page_id__in=pages).values_list(
                "workspace_id", "key", "page_id"
            )
        }
        moves = defaultdict(list)
        rest = wrote.filter(workspace_id__in=spaces).exclude(id__in=[row["id"] for row in along])
        for move in rest.filter(old_key__in={key for _, key in on}).order_by("id"):
            moves[on.get((move.workspace_id, move.old_key))].append(move)
        for row in some:
            page = page_of.get((row["workspace_id"], row["old_key"]))
            came_with = moves[page] if page else []
            # With more than one, which it came with isn't known.
            if len(came_with) == 1:
                came_with[0].keys.append([row["old_key"], "variant"])
                came_with[0].save(update_fields=["keys"])
        Move.objects.filter(id__in=[row["id"] for row in some]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("changes", "0005_moves"),
    ]

    operations = [
        migrations.AddField(model_name="move", name="lists", field=models.JSONField(null=True)),
        migrations.AddField(model_name="move", name="split", field=models.JSONField(default=list)),
        migrations.RunPython(aliases, migrations.RunPython.noop),
    ]
