"""Take the score off drafts nobody has saved.

Before decision 0038's follow-ups, a rebuild or a term change scored a draft nobody had written
in (revision 0) against its empty page, so it showed 0 and pulled the workspace average down.
Such a draft is never scored: it is "Not started". No scorer runs here; the score is cleared.
"""

from django.db import migrations


def clear(apps, schema_editor):
    Draft = apps.get_model("briefs", "Draft")
    # Every workspace's drafts: the rule is the same for each, and nothing reads across them.
    Draft.objects.filter(revision=0, score__isnull=False).update(score=None, scorer="")


class Migration(migrations.Migration):
    dependencies = [
        ("briefs", "0011_share_link_token_sealed"),
    ]

    operations = [
        migrations.RunPython(clear, migrations.RunPython.noop),
    ]
