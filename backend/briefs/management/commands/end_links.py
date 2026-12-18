"""End every share link, for when a copy of the links may have got out.

    docker compose exec web python manage.py end_links

A backup made before share links were sealed (docs/decisions/0042) holds every
token readable, and a session taken from any backup could have copied links
from the Links screen. Ending them all makes those copies useless; owners make
new links to send again.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import Workspace
from briefs.models import ShareLink


class Command(BaseCommand):
    help = "End every share link in every workspace. Owners make new ones to send again."

    def handle(self, *args, **options) -> None:
        now, ended = timezone.now(), 0
        for workspace in Workspace.objects.all():
            # The same update as ending one link, so it waits for any save already under way.
            ended += (
                ShareLink.objects.in_workspace(workspace).filter(revoked__isnull=True).update(revoked=now)
            )
        plural = "" if ended == 1 else "s"
        self.stdout.write(f"Ended {ended} share link{plural}. Make new ones to send again.")
