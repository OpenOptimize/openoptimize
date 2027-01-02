"""End every share link, for when a copy of the links may have leaked.

    docker compose exec web python manage.py end_links

A backup made before share links were sealed (docs/decisions/0042) holds every
token readable, a backup together with the link key gives them up too, and a
session taken from any backup could have copied links from the Links screen.
Changing the key does not stop links already read. Ending them all makes those
copies useless; owners make new links to send again.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Workspace
from briefs.models import ShareLink
from sharing.models import SiteLink


class Command(BaseCommand):
    help = "End every share link in every workspace. Owners make new ones to send again."

    def handle(self, *args, **options) -> None:
        now, ended = timezone.now(), 0
        for workspace in Workspace.objects.all():
            for links in (
                ShareLink.objects.in_workspace(workspace),
                SiteLink.objects.in_workspace(workspace),
            ):
                with transaction.atomic():
                    # Lock the links in id order, as deleting a brief does (docs/decisions/0038).
                    # A plain update locks them in whatever order it finds them, and could deadlock
                    # with a delete that holds one link and waits for another.
                    ids = list(
                        links.select_for_update()
                        .filter(revoked__isnull=True)
                        .order_by("id")
                        .values_list("id", flat=True)
                    )
                    ended += links.filter(id__in=ids).update(revoked=now)
        plural = "" if ended == 1 else "s"
        self.stdout.write(f"Ended {ended} share link{plural}. Make new ones to send again.")
