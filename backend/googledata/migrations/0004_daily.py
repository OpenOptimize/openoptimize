"""Daily imports: what a property needs to remember, and turning them on for the ones imported
by hand before there was a schedule (docs/decisions/0082)."""

import hashlib
from datetime import date, timedelta

from django.db import migrations, models
from django.utils import timezone

KIND = "import_search_console_daily"


def ask_again(apps, schema_editor) -> None:
    """When these were refused, and by which account, isn't known."""
    apps.get_model("googledata", "SearchGap").objects.update(times=0, until=None)


def switch_on(apps, schema_editor) -> None:
    Property = apps.get_model("googledata", "Property")
    SearchDay = apps.get_model("googledata", "SearchDay")
    Job = apps.get_model("briefs", "Job")
    Schedule = apps.get_model("briefs", "Schedule")
    now = timezone.now()
    # How far back each import was asked to go is only in the jobs that did it.
    asked: dict[str, date] = {}
    jobs = Job.objects.filter(kind="import_search_console").values_list("payload", flat=True)
    for payload in jobs.iterator():
        since = date.fromisoformat(payload["since"])
        which = payload["property_id"]
        asked[which] = min(asked.get(which, since), since)
    # Those no site uses too: one can be chosen again before the job that removes it has run.
    for row in Property.objects.exclude(status="idle"):
        days = SearchDay.objects.filter(property_id=row.id).order_by("day")
        row.since = asked.get(str(row.id)) or days.values_list("day", flat=True).first()
        row.first_asked_at = row.imported_at or now
        row.save(update_fields=["since", "first_asked_at"])
        # Spread over the next day, so a restart after upgrading doesn't start them all at once.
        offset = int(hashlib.sha256(str(row.id).encode()).hexdigest(), 16) % 86_400
        Schedule.objects.get_or_create(
            workspace_id=row.workspace_id,
            kind=KIND,
            subject=row.id,
            defaults={"due": now + timedelta(seconds=offset + 1)},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("briefs", "0021_schedule"),
        ("googledata", "0003_everything_else"),
    ]

    operations = [
        migrations.AddField("property", "by_itself", models.BooleanField(default=False)),
        migrations.AddField("property", "first_asked_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("property", "since", models.DateField(blank=True, null=True)),
        migrations.AddField("searchgap", "asked", models.DateTimeField(default=timezone.now)),
        migrations.RunPython(ask_again, migrations.RunPython.noop),
        migrations.RunPython(switch_on, migrations.RunPython.noop),
    ]
